/**
 * documentDocx.ts
 *
 * Browser-local DOCX (OOXML) generator with zero external dependencies.
 * Produces valid uncompressed (stored) ZIP packages containing:
 *  - [Content_Types].xml
 *  - _rels/.rels
 *  - word/document.xml
 *  - word/styles.xml
 *  - word/_rels/document.xml.rels
 */
import { aiMetadata, labelAiText } from './aiLabeling';
import { formatBattlePackCitationMetadata, type BattlePackResponse } from '../api/battle-pack';

// CRC32 Lookup Table for standard IEEE 802.3 polynomial
const CRC32_TABLE = new Uint32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let k = 0; k < 8; k++) {
    c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
  }
  CRC32_TABLE[i] = c >>> 0;
}

/**
 * Computes standard CRC-32 checksum for a Uint8Array.
 */
export function calculateCrc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    const b = bytes[i] ?? 0;
    const tableVal = CRC32_TABLE[(crc ^ b) & 0xff] ?? 0;
    crc = (crc >>> 8) ^ tableVal;
  }
  return (crc ^ 0xffffffff) >>> 0;
}

interface ZipEntry {
  name: string;
  data: Uint8Array;
}

/**
 * Creates an uncompressed (stored) ZIP archive adhering to PKWare spec:
 * - Compression method 0 (stored)
 * - General purpose bit flag 0x0800 (bit 11: UTF-8 filename encoding)
 * - Local file headers + payload
 * - Central directory file headers with matching offsets & CRC-32
 * - End of Central Directory record (22 bytes)
 */
export function createStoredZip(entries: ZipEntry[]): Uint8Array {
  const encoder = new TextEncoder();
  const prepared = entries.map((entry) => {
    const nameBytes = encoder.encode(entry.name);
    const dataBytes = entry.data;
    const crc = calculateCrc32(dataBytes);
    return {
      nameBytes,
      dataBytes,
      crc,
      localHeaderOffset: 0,
    };
  });

  let localHeadersSize = 0;
  let cdSize = 0;
  for (const item of prepared) {
    localHeadersSize += 30 + item.nameBytes.length + item.dataBytes.length;
    cdSize += 46 + item.nameBytes.length;
  }
  const totalSize = localHeadersSize + cdSize + 22;
  const buffer = new Uint8Array(totalSize);
  const view = new DataView(buffer.buffer, buffer.byteOffset, buffer.byteLength);

  let offset = 0;

  // 1. Local file headers and payload
  for (const item of prepared) {
    item.localHeaderOffset = offset;

    // Local file header signature: 0x04034b50
    view.setUint32(offset, 0x04034b50, true);
    // Version needed to extract: 20
    view.setUint16(offset + 4, 20, true);
    // General purpose bit flag: 0x0800 (UTF-8 filename)
    view.setUint16(offset + 6, 0x0800, true);
    // Compression method: 0 (stored)
    view.setUint16(offset + 8, 0, true);
    // Last mod file time: 0
    view.setUint16(offset + 10, 0, true);
    // Last mod file date: 0
    view.setUint16(offset + 12, 0, true);
    // CRC-32
    view.setUint32(offset + 14, item.crc, true);
    // Compressed size
    view.setUint32(offset + 18, item.dataBytes.length, true);
    // Uncompressed size
    view.setUint32(offset + 22, item.dataBytes.length, true);
    // Filename length
    view.setUint16(offset + 26, item.nameBytes.length, true);
    // Extra field length: 0
    view.setUint16(offset + 28, 0, true);

    offset += 30;

    buffer.set(item.nameBytes, offset);
    offset += item.nameBytes.length;

    buffer.set(item.dataBytes, offset);
    offset += item.dataBytes.length;
  }

  const centralDirectoryOffset = offset;

  // 2. Central directory headers
  for (const item of prepared) {
    // Central directory header signature: 0x02014b50
    view.setUint32(offset, 0x02014b50, true);
    // Version made by: 20
    view.setUint16(offset + 4, 20, true);
    // Version needed to extract: 20
    view.setUint16(offset + 6, 20, true);
    // General purpose bit flag: 0x0800 (UTF-8)
    view.setUint16(offset + 8, 0x0800, true);
    // Compression method: 0 (stored)
    view.setUint16(offset + 10, 0, true);
    // Last mod file time: 0
    view.setUint16(offset + 12, 0, true);
    // Last mod file date: 0
    view.setUint16(offset + 14, 0, true);
    // CRC-32
    view.setUint32(offset + 16, item.crc, true);
    // Compressed size
    view.setUint32(offset + 20, item.dataBytes.length, true);
    // Uncompressed size
    view.setUint32(offset + 24, item.dataBytes.length, true);
    // Filename length
    view.setUint16(offset + 28, item.nameBytes.length, true);
    // Extra field length: 0
    view.setUint16(offset + 30, 0, true);
    // File comment length: 0
    view.setUint16(offset + 32, 0, true);
    // Disk number start: 0
    view.setUint16(offset + 34, 0, true);
    // Internal file attributes: 0
    view.setUint16(offset + 36, 0, true);
    // External file attributes: 0
    view.setUint32(offset + 38, 0, true);
    // Relative offset of local header
    view.setUint32(offset + 42, item.localHeaderOffset, true);

    offset += 46;

    buffer.set(item.nameBytes, offset);
    offset += item.nameBytes.length;
  }

  const centralDirectorySize = offset - centralDirectoryOffset;

  // 3. End of Central Directory record (22 bytes)
  // EOCD signature: 0x06054b50
  view.setUint32(offset, 0x06054b50, true);
  // Number of this disk: 0
  view.setUint16(offset + 4, 0, true);
  // Disk where central directory starts: 0
  view.setUint16(offset + 6, 0, true);
  // Number of central directory records on this disk
  view.setUint16(offset + 8, prepared.length, true);
  // Total number of central directory records
  view.setUint16(offset + 10, prepared.length, true);
  // Size of central directory
  view.setUint32(offset + 12, centralDirectorySize, true);
  // Offset of central directory
  view.setUint32(offset + 16, centralDirectoryOffset, true);
  // ZIP comment length: 0
  view.setUint16(offset + 20, 0, true);

  return buffer;
}

/**
 * Filters out illegal XML 1.0 characters and unpaired/isolated surrogates.
 * Valid XML 1.0 chars: #x9 | #xA | #xD | [#x20-#xD7FF] | [#xE000-#xFFFD] | [#x10000-#x10FFFF]
 */
export function sanitizeXmlText(input: string): string {
  if (!input) return '';
  let result = '';
  for (let i = 0; i < input.length; i++) {
    const code = input.charCodeAt(i);
    const currChar = input[i] ?? '';
    if (code === 0x09 || code === 0x0a || code === 0x0d) {
      result += currChar;
    } else if (code < 0x20 || code === 0x7f) {
      // Discard ASCII control chars
      continue;
    } else if (code >= 0xd800 && code <= 0xdbff) {
      // High surrogate: check if followed by valid low surrogate
      if (i + 1 < input.length) {
        const nextCode = input.charCodeAt(i + 1);
        if (nextCode >= 0xdc00 && nextCode <= 0xdfff) {
          result += currChar + (input[i + 1] ?? '');
          i++; // Skip paired low surrogate
          continue;
        }
      }
      // Isolated high surrogate - discard
      continue;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      // Isolated low surrogate - discard
      continue;
    } else if (code === 0xfffe || code === 0xffff) {
      // Noncharacters - discard
      continue;
    } else {
      result += currChar;
    }
  }
  return result;
}

/**
 * Escapes special XML markup characters.
 */
export function escapeXml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

/**
 * Converts a text line into WordprocessingML run elements.
 * Handles \t by emitting <w:tab/> so tab stops are natively preserved in Word.
 */
function renderParagraphContent(text: string): string {
  if (!text) {
    return '';
  }
  const parts = text.split('\t');
  let xml = '';
  for (let i = 0; i < parts.length; i++) {
    if (i > 0) {
      xml += '<w:tab/>';
    }
    const part = parts[i] ?? '';
    if (part.length > 0) {
      xml += `<w:t xml:space="preserve">${escapeXml(part)}</w:t>`;
    }
  }
  return xml;
}

/**
 * Builds a single paragraph XML element.
 * Empty lines are rendered as empty paragraphs to preserve original layout.
 */
function buildBodyParagraphXml(line: string): string {
  if (!line) {
    return '<w:p><w:pPr><w:spacing w:line="360" w:lineRule="auto" w:after="120"/><w:rPr><w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:pPr></w:p>';
  }
  const contentXml = renderParagraphContent(line);
  return `<w:p><w:pPr><w:spacing w:line="360" w:lineRule="auto" w:after="120"/><w:rPr><w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:pPr><w:r><w:rPr><w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr>${contentXml}</w:r></w:p>`;
}

const CONTENT_TYPES_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>`;

const ROOT_RELS_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>`;

function documentZip(documentXml: string, title: string, labeledText: string | null): Uint8Array {
  let types = CONTENT_TYPES_XML;
  let rels = ROOT_RELS_XML;
  const parts = new Map([
    ['word/document.xml', documentXml],
    ['word/styles.xml', STYLES_XML],
    ['word/_rels/document.xml.rels', DOCUMENT_RELS_XML],
  ]);
  if (labeledText !== null) {
    const { id, label, producer, generated } = aiMetadata(labeledText);
    const xml = (value: string) => escapeXml(sanitizeXmlText(value));
    types = types.replace('</Types>', `
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/custom.xml" ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/>
</Types>`);
    rels = rels.replace('</Relationships>', `
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>
</Relationships>`);
    parts.set('docProps/core.xml', `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>${xml(title)}</dc:title>
  <dc:creator>${xml(producer)}</dc:creator>
  <dc:description>${xml(label)}</dc:description>
  <cp:keywords>${xml(`AIGC ${id}`)}</cp:keywords>
  <dc:identifier>${xml(id)}</dc:identifier>
  <dcterms:created xsi:type="dcterms:W3CDTF">${new Date().toISOString()}</dcterms:created>
</cp:coreProperties>`);
    const fmtid = '{D5CDD505-2E9C-101B-9397-08002B2CF9AE}';
    parts.set('docProps/custom.xml', `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <property fmtid="${fmtid}" pid="2" name="AIGC_Label"><vt:lpwstr>${xml(label)}</vt:lpwstr></property>
  <property fmtid="${fmtid}" pid="3" name="AIGC_ContentID"><vt:lpwstr>${xml(id)}</vt:lpwstr></property>
  <property fmtid="${fmtid}" pid="4" name="AIGC_Producer"><vt:lpwstr>${xml(producer)}</vt:lpwstr></property>
  <property fmtid="${fmtid}" pid="5" name="AIGC_Generated"><vt:bool>${generated}</vt:bool></property>
</Properties>`);
  }
  const encoder = new TextEncoder();
  return createStoredZip([
    { name: '[Content_Types].xml', data: encoder.encode(types) },
    { name: '_rels/.rels', data: encoder.encode(rels) },
    ...Array.from(parts, ([name, data]) => ({ name, data: encoder.encode(data) })),
  ]);
}

const DOCUMENT_RELS_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>`;

const STYLES_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>
        <w:sz w:val="24"/>
        <w:szCs w:val="24"/>
        <w:lang w:val="zh-CN"/>
      </w:rPr>
    </w:rPrDefault>
    <w:pPrDefault>
      <w:pPr>
        <w:spacing w:line="360" w:lineRule="auto" w:after="120"/>
      </w:pPr>
    </w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:qFormat/>
    <w:rPr>
      <w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>
      <w:sz w:val="24"/>
      <w:szCs w:val="24"/>
    </w:rPr>
  </w:style>
</w:styles>`;

const DRAFT_DISCLAIMER_TEXT =
  '声明：本文书草稿由要素式文书起草工具辅助生成，内容仅供参考，不具有律师函或司法裁判文书效力。请根据实际情况核对修改并妥善保存。仅在点击保存版本至案件时存入该案件；下载/复制不会自动发送。';

/**
 * Pure function: generates DOCX OOXML ZIP Uint8Array from title and body.
 * Throws friendly error if body is blank.
 */
export function createDocumentDocx(title: string, body: string, ai: boolean | string = false): Uint8Array {
  if (typeof body !== 'string' || !body.trim()) {
    throw new Error('文书正文不可为空，请先填写或起草正文内容后再导出。');
  }

  const cleanTitle = (title || '').trim() || '维权文书';
  const sanitizedTitle = sanitizeXmlText(cleanTitle);
  const escapedTitle = escapeXml(sanitizedTitle);

  const labeledText = ai ? labelAiText(body, typeof ai === 'string' ? ai : body) : null;
  const sanitizedBody = sanitizeXmlText(labeledText ?? body);
  const lines = sanitizedBody.split(/\r\n|\r|\n/);
  const bodyParagraphsXml = lines.map((line) => buildBodyParagraphXml(line)).join('');

  // OOXML child element ordering in <w:pPr>:
  //   1. <w:pBdr> (if present)
  //   2. <w:spacing> (if present)
  //   3. <w:jc> (if present)
  //   4. <w:rPr>
  // OOXML child element ordering in <w:rPr>:
  //   <w:rFonts> -> <w:b> -> <w:color> -> <w:sz> -> <w:szCs>
  //
  // Title: 18pt bold centered (sz=36 half-points)
  // Body: 12pt SimSun (sz=24 half-points)
  // Disclaimer: separate paragraph with top separator line
  // Section: A4 page size (11906 x 16838 dxa) with 1440 dxa (1 inch) margins
  const documentXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:body>
    <w:p>
      <w:pPr>
        <w:spacing w:before="240" w:after="240" w:line="400" w:lineRule="auto"/>
        <w:jc w:val="center"/>
        <w:rPr>
          <w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>
          <w:b/>
          <w:bCs/>
          <w:sz w:val="36"/>
          <w:szCs w:val="36"/>
        </w:rPr>
      </w:pPr>
      <w:r>
        <w:rPr>
          <w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>
          <w:b/>
          <w:bCs/>
          <w:sz w:val="36"/>
          <w:szCs w:val="36"/>
        </w:rPr>
        <w:t xml:space="preserve">${escapedTitle}</w:t>
      </w:r>
    </w:p>
    ${bodyParagraphsXml}
    <w:p>
      <w:pPr>
        <w:pBdr>
          <w:top w:val="single" w:sz="6" w:space="8" w:color="CCCCCC"/>
        </w:pBdr>
        <w:spacing w:before="360" w:after="120" w:line="280" w:lineRule="auto"/>
        <w:rPr>
          <w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>
          <w:color w:val="666666"/>
          <w:sz w:val="18"/>
          <w:szCs w:val="18"/>
        </w:rPr>
      </w:pPr>
      <w:r>
        <w:rPr>
          <w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>
          <w:color w:val="666666"/>
          <w:sz w:val="18"/>
          <w:szCs w:val="18"/>
        </w:rPr>
        <w:t xml:space="preserve">${escapeXml(DRAFT_DISCLAIMER_TEXT)}</w:t>
      </w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>
      <w:cols w:space="720"/>
      <w:docGrid w:linePitch="312"/>
    </w:sectPr>
  </w:body>
</w:document>`;

  return documentZip(documentXml, cleanTitle, labeledText);
}

/**
 * Generates a clean, safe filename with timestamp and random suffix.
 */
export function generateSafeDocxFilename(prefix = 'legal-document'): string {
  const cleanPrefix = prefix.toLowerCase().replace(/[^a-z0-9_-]/g, '') || 'document';
  const timestamp = Date.now();
  const randomSuffix = Math.random().toString(36).substring(2, 8);
  return `${cleanPrefix}-${timestamp}-${randomSuffix}.docx`;
}

/**
 * Triggers browser download of a DOCX file and revokes object URL after download.
 * Returns the downloaded filename.
 */
import { downloadBlob } from './download';

export function downloadDocumentDocx(title: string, body: string, customFilename?: string, ai: boolean | string = false): string {
  const bytes = createDocumentDocx(title, body, ai);
  const filename = customFilename || generateSafeDocxFilename('legal-document');

  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return filename;
  }

  const blob = new Blob([bytes as any], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  downloadBlob(blob, filename);

  return filename;
}

// ---------------------------------------------------------------------------
// Structured OOXML Table (<w:tbl>) DOCX Builders (Milestone 2)
// ---------------------------------------------------------------------------

export interface StructuredDocxTable {
  heading?: string;
  columns: string[];
  columnWidthsPct?: number[];
  rows: string[][];
}

export interface StructuredDocxSection {
  heading?: string;
  paragraphs?: string[];
  table?: StructuredDocxTable;
}

export interface StructuredTableDocxSpec {
  aiGenerated?: boolean;
  title: string;
  subtitle?: string;
  notice?: string;
  sections: StructuredDocxSection[];
  disclaimer?: string;
}

export interface PleadingTemplateRow {
  label?: string;
  field?: string;
  name?: string;
  value?: string | null;
  hint?: string | null;
  placeholder?: string | null;
}

export interface PleadingTemplateSection {
  title?: string;
  heading?: string;
  rows?: Array<PleadingTemplateRow | [string, string]>;
  notes?: string[];
}

export interface PleadingTemplateInput {
  title: string;
  subtitle?: string;
  notice?: string;
  sections: PleadingTemplateSection[];
  disclaimer?: string;
}

export interface WorkbenchHandoffDocxInput {
  caseTitle: string;
  exportedAt?: string;
  redacted: boolean;
  redactionNotice?: string;
  summary?: string;
  facts?: Array<{ label: string; value: string }>;
  evidence: Array<{ name: string; status: string; purpose: string; notes: string }>;
  timeline: Array<{ happened_on: string | null; title: string; confirmed: boolean; notes: string }>;
  claims: Array<{ title: string; linksSummary: string; gaps: string }>;
  reminders: Array<{ date: string; title: string; done: boolean }>;
  disclaimer?: string;
}

const USABLE_PAGE_WIDTH_DXA = 9026; // A4 (11906) - left(1440) - right(1440)

const STRUCTURED_DEFAULT_DISCLAIMER =
  '免责与核对声明：本文档由维权助手工具依据用户填写内容与本地结构化模板生成，仅供参考与整理留档，不构成正式法律意见或司法裁判结论。正式提交前请务必核对当事人信息、金额、日期与原件材料。';

/**
 * Redacts Chinese mobile numbers, 18-digit ID card numbers, and email addresses
 * for safe lawyer/filing handoff exports when redaction is enabled.
 */
export function redactSensitiveText(input: string): string {
  if (!input) return '';
  return input
    // 18-digit PRC Resident ID numbers
    .replace(
      /(?<!\d)(\d{4})\d{10}(\d{3}[\dXx])(?!\d)/g,
      '$1**********$2'
    )
    // Mainland China 11-digit mobile numbers
    .replace(
      /(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)/g,
      '$1****$2'
    )
    // Email addresses
    .replace(
      /([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})/g,
      '$1***$3'
    );
}

function normalizeColumnWidthsDxa(colCount: number, widthsPct?: number[]): number[] {
  if (colCount <= 0) return [];
  let weights: number[];
  if (Array.isArray(widthsPct) && widthsPct.length === colCount && widthsPct.every((w) => Number.isFinite(w) && w > 0)) {
    weights = widthsPct;
  } else if (colCount === 2) {
    weights = [28, 72];
  } else {
    weights = Array.from({ length: colCount }, () => 1);
  }
  const sum = weights.reduce((acc, w) => acc + w, 0);
  const widths = weights.map((w) => Math.max(600, Math.floor((USABLE_PAGE_WIDTH_DXA * w) / sum)));
  const allocated = widths.reduce((acc, w) => acc + w, 0);
  const diff = USABLE_PAGE_WIDTH_DXA - allocated;
  if (widths.length > 0) {
    widths[widths.length - 1] = (widths[widths.length - 1] ?? 0) + diff;
  }
  return widths;
}

function buildStyledParagraphXml(
  text: string,
  options: {
    sizeHalfPt?: number;
    bold?: boolean;
    color?: string;
    align?: 'left' | 'center' | 'right';
    spaceBefore?: number;
    spaceAfter?: number;
    line?: number;
    shadingFill?: string;
    leftBorderColor?: string;
    bottomBorderColor?: string;
    topBorderColor?: string;
  } = {}
): string {
  const sz = options.sizeHalfPt ?? 22;
  const line = options.line ?? 320;
  const before = options.spaceBefore ?? 40;
  const after = options.spaceAfter ?? 100;
  const sanitized = sanitizeXmlText(text || '');

  const pBdrParts: string[] = [];
  if (options.topBorderColor) {
    pBdrParts.push(`<w:top w:val="single" w:sz="6" w:space="8" w:color="${options.topBorderColor}"/>`);
  }
  if (options.leftBorderColor) {
    pBdrParts.push(`<w:left w:val="single" w:sz="18" w:space="8" w:color="${options.leftBorderColor}"/>`);
  }
  if (options.bottomBorderColor) {
    pBdrParts.push(`<w:bottom w:val="single" w:sz="6" w:space="4" w:color="${options.bottomBorderColor}"/>`);
  }
  const pBdrXml = pBdrParts.length > 0 ? `<w:pBdr>${pBdrParts.join('')}</w:pBdr>` : '';
  const shdXml = options.shadingFill
    ? `<w:shd w:val="clear" w:color="auto" w:fill="${options.shadingFill}"/>`
    : '';
  const jcXml = options.align ? `<w:jc w:val="${options.align}"/>` : '';

  const rPrInner = [
    '<w:rFonts w:ascii="SimSun" w:eastAsia="SimSun" w:hAnsi="SimSun" w:cs="SimSun"/>',
    options.bold ? '<w:b/><w:bCs/>' : '',
    options.color ? `<w:color w:val="${options.color}"/>` : '',
    `<w:sz w:val="${sz}"/><w:szCs w:val="${sz}"/>`,
  ].join('');

  const pPrXml = `<w:pPr>${pBdrXml}${shdXml}<w:spacing w:before="${before}" w:after="${after}" w:line="${line}" w:lineRule="auto"/>${jcXml}<w:rPr>${rPrInner}</w:rPr></w:pPr>`;

  if (!sanitized) {
    return `<w:p>${pPrXml}</w:p>`;
  }

  const contentXml = renderParagraphContent(sanitized);
  return `<w:p>${pPrXml}<w:r><w:rPr>${rPrInner}</w:rPr>${contentXml}</w:r></w:p>`;
}

function buildCellParagraphsXml(cellText: string, isHeader: boolean): string {
  const sanitized = sanitizeXmlText(cellText ?? '');
  const lines = sanitized.split(/\r\n|\r|\n/);
  const effectiveLines = lines.length > 0 ? lines : [''];
  return effectiveLines
    .map((line) =>
      buildStyledParagraphXml(line, {
        sizeHalfPt: isHeader ? 21 : 20,
        bold: isHeader,
        color: isHeader ? '1E3A5F' : '171717',
        spaceBefore: 20,
        spaceAfter: 20,
        line: 280,
      })
    )
    .join('');
}

function buildTableXml(table: StructuredDocxTable): string {
  const colCount = Math.max(
    table.columns.length,
    ...table.rows.map((r) => (Array.isArray(r) ? r.length : 0))
  );
  if (colCount === 0) {
    return '';
  }

  const widths = normalizeColumnWidthsDxa(colCount, table.columnWidthsPct);
  const gridColsXml = widths.map((w) => `<w:gridCol w:w="${w}"/>`).join('');

  const headerCells = Array.from({ length: colCount }, (_, idx) => table.columns[idx] ?? '');
  const headerRowXml =
    `<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>` +
    headerCells
      .map(
        (colLabel, idx) =>
          `<w:tc><w:tcPr><w:tcW w:w="${widths[idx] ?? 2000}" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="EEF2F7"/><w:vAlign w:val="center"/></w:tcPr>${buildCellParagraphsXml(colLabel, true)}</w:tc>`
      )
      .join('') +
    `</w:tr>`;

  const safeRows = table.rows.length > 0 ? table.rows : [Array.from({ length: colCount }, (_, i) => (i === 0 ? '暂无记录' : '—'))];
  const bodyRowsXml = safeRows
    .map((row) => {
      const cellsXml = Array.from({ length: colCount }, (_, idx) => {
        const cellVal = row[idx] ?? '';
        const shadeKeyCol = colCount === 2 && idx === 0;
        const shdXml = shadeKeyCol
          ? '<w:shd w:val="clear" w:color="auto" w:fill="F8FAFC"/>'
          : '';
        return `<w:tc><w:tcPr><w:tcW w:w="${widths[idx] ?? 2000}" w:type="dxa"/>${shdXml}<w:vAlign w:val="center"/></w:tcPr>${buildCellParagraphsXml(cellVal, shadeKeyCol)}</w:tc>`;
      }).join('');
      return `<w:tr><w:trPr><w:cantSplit/></w:trPr>${cellsXml}</w:tr>`;
    })
    .join('');

  const tblPrXml = `<w:tblPr><w:tblW w:w="${USABLE_PAGE_WIDTH_DXA}" w:type="dxa"/><w:tblBorders><w:top w:val="single" w:sz="6" w:space="0" w:color="B8C4D4"/><w:left w:val="single" w:sz="6" w:space="0" w:color="B8C4D4"/><w:bottom w:val="single" w:sz="6" w:space="0" w:color="B8C4D4"/><w:right w:val="single" w:sz="6" w:space="0" w:color="B8C4D4"/><w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/><w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/></w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="80" w:type="dxa"/><w:left w:w="120" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tblCellMar></w:tblPr>`;

  const headingXml = table.heading
    ? buildStyledParagraphXml(table.heading, {
        sizeHalfPt: 24,
        bold: true,
        color: '1E3A5F',
        spaceBefore: 160,
        spaceAfter: 80,
      })
    : '';

  // Spacer paragraph after table prevents adjacent OOXML tables from merging
  const spacerXml = buildStyledParagraphXml('', { sizeHalfPt: 12, spaceBefore: 0, spaceAfter: 80, line: 160 });

  return `${headingXml}<w:tbl>${tblPrXml}<w:tblGrid>${gridColsXml}</w:tblGrid>${headerRowXml}${bodyRowsXml}</w:tbl>${spacerXml}`;
}

/**
 * Pure function: generates a structured DOCX (OOXML ZIP Uint8Array) with real
 * Word tables (<w:tbl>), shaded headers, borders, narrative sections, and disclaimer.
 */
export function createStructuredTableDocx(spec: StructuredTableDocxSpec): Uint8Array {
  const cleanTitle = (spec.title || '').trim();
  if (!cleanTitle) {
    throw new Error('文档标题不可为空，无法导出 Word 文件。');
  }
  if (!Array.isArray(spec.sections) || spec.sections.length === 0) {
    throw new Error('文档内容不可为空，至少需要一个章节或表格。');
  }

  const bodyParts: string[] = [];

  // Title (18pt bold centered)
  bodyParts.push(
    buildStyledParagraphXml(cleanTitle, {
      sizeHalfPt: 36,
      bold: true,
      color: '1E3A5F',
      align: 'center',
      spaceBefore: 120,
      spaceAfter: spec.subtitle ? 80 : 200,
      line: 400,
    })
  );

  // Subtitle
  if (spec.subtitle && spec.subtitle.trim()) {
    bodyParts.push(
      buildStyledParagraphXml(spec.subtitle.trim(), {
        sizeHalfPt: 20,
        color: '525252',
        align: 'center',
        spaceBefore: 0,
        spaceAfter: 180,
        line: 300,
      })
    );
  }

  // Optional notice callout
  if (spec.notice && spec.notice.trim()) {
    bodyParts.push(
      buildStyledParagraphXml(spec.notice.trim(), {
        sizeHalfPt: 20,
        color: '3F3F46',
        spaceBefore: 40,
        spaceAfter: 160,
        line: 300,
        shadingFill: 'F0F5FA',
        leftBorderColor: '1E3A5F',
      })
    );
  }

  // Sections
  for (const section of spec.sections) {
    if (section.heading && section.heading.trim()) {
      bodyParts.push(
        buildStyledParagraphXml(section.heading.trim(), {
          sizeHalfPt: 26,
          bold: true,
          color: '1E3A5F',
          spaceBefore: 200,
          spaceAfter: 100,
          bottomBorderColor: 'CBD5E1',
        })
      );
    }

    if (Array.isArray(section.paragraphs)) {
      for (const para of section.paragraphs) {
        const lines = sanitizeXmlText(para ?? '').split(/\r\n|\r|\n/);
        for (const line of lines) {
          bodyParts.push(
            buildStyledParagraphXml(line, {
              sizeHalfPt: 22,
              color: '171717',
              spaceBefore: 20,
              spaceAfter: 80,
              line: 340,
            })
          );
        }
      }
    }

    if (section.table) {
      bodyParts.push(buildTableXml(section.table));
    }
  }

  // Disclaimer footer
  const disclaimerText = (spec.disclaimer || '').trim() || STRUCTURED_DEFAULT_DISCLAIMER;
  bodyParts.push(
    buildStyledParagraphXml(disclaimerText, {
      sizeHalfPt: 18,
      color: '666666',
      spaceBefore: 280,
      spaceAfter: 100,
      line: 280,
      topBorderColor: 'CCCCCC',
    })
  );

  const label = spec.aiGenerated ? labelAiText(JSON.stringify({
    title: spec.title, sections: spec.sections,
  })) : null;
  if (label) {
    const { id, label: disclosure } = aiMetadata(label);
    bodyParts.push(buildBodyParagraphXml(disclosure), buildBodyParagraphXml(`内容标识 ID：${id}`));
  }

  const documentXml = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:body>
    ${bodyParts.join('\n    ')}
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>
      <w:cols w:space="720"/>
      <w:docGrid w:linePitch="312"/>
    </w:sectPr>
  </w:body>
</w:document>`;

  return documentZip(documentXml, cleanTitle, label);
}

/**
 * Generates a browser Blob for a structured table DOCX document.
 */
export function buildStructuredTableDocxBlob(spec: StructuredTableDocxSpec): Blob {
  const bytes = createStructuredTableDocx(spec);
  return new Blob([bytes as any], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
}

/**
 * Converts a Supreme Court elements-style pleading / labor arbitration template
 * into a StructuredTableDocxSpec ready for buildStructuredTableDocxBlob.
 */
export function buildPleadingDocxSpec(template: PleadingTemplateInput): StructuredTableDocxSpec {
  const sections: StructuredDocxSection[] = (template.sections || []).map((sec, idx) => {
    const heading = (sec.title || sec.heading || `第 ${idx + 1} 部分`).trim();
    const rows: string[][] = (sec.rows || []).map((row) => {
      if (Array.isArray(row)) {
        return [String(row[0] ?? ''), String(row[1] ?? '')];
      }
      const label = (row.label || row.field || row.name || '要素项').trim();
      const rawVal = typeof row.value === 'string' ? row.value.trim() : '';
      const hint = (row.hint || row.placeholder || '').trim();
      const valueText = rawVal || (hint ? `【待填写：${hint}】` : '【待填写】');
      return [label, valueText];
    });
    return {
      heading,
      paragraphs: Array.isArray(sec.notes) && sec.notes.length > 0 ? sec.notes : undefined,
      table: {
        columns: ['要素栏目', '填写内容 / 说明'],
        columnWidthsPct: [30, 70],
        rows,
      },
    };
  });

  return {
    title: (template.title || '').trim() || '要素式起诉状 / 仲裁申请书（草稿）',
    subtitle: template.subtitle || '参照最高人民法院要素式示范文本结构整理 · 提交前请逐项核对补充',
    notice:
      template.notice ||
      '填写提示：带【待填写】字样的栏目请结合身份证件、工商公示信息、合同及付款凭证补充完整；落款处请手写签名并注明日期。',
    sections: sections.length > 0 ? sections : [{ heading: '基本要素', table: { columns: ['要素栏目', '填写内容'], rows: [['说明', '请补充案件事实与诉求']] } }],
    disclaimer:
      template.disclaimer ||
      '声明：本要素式文书草稿仅供参考整理使用，不构成律师代理意见。正式立案或仲裁申请前请核对受理机关最新格式要求并附齐证据清单。',
  };
}

/**
 * Converts Case Workbench state into a lawyer/filing-ready structured DOCX handoff package,
 * honoring the user's PII redaction setting identically to Markdown handoff export.
 */
export function buildWorkbenchHandoffDocxSpec(input: WorkbenchHandoffDocxInput): StructuredTableDocxSpec {
  const safe = (text: string | null | undefined): string => {
    const raw = (text ?? '').trim();
    return input.redacted ? redactSensitiveText(raw) : raw;
  };

  const title = `${safe(input.caseTitle) || '案件'} — 办理交接材料包`;
  const exportedAt = input.exportedAt || new Date().toLocaleString('zh-CN');
  const subtitle = `导出时间：${exportedAt} · ${input.redacted ? '已启用敏感信息部分隐匿（手机号/身份证号/邮箱）' : '未启用脱敏（导出前请自行核对隐私信息）'}`;
  const notice =
    input.redactionNotice ||
    (input.redacted
      ? '脱敏说明：已对导出内容中的中国大陆手机号、18位身份证号与电子邮箱作部分遮蔽；姓名、住址、银行卡号等仍须您在发送给律师或受理机构前人工核对。'
      : '隐私提示：当前未开启自动脱敏，发送前请确认接收方身份并核对是否需要隐去无关个人隐私信息。');

  const sections: StructuredDocxSection[] = [];

  if (input.summary && input.summary.trim()) {
    sections.push({
      heading: '一、案情摘要',
      paragraphs: [safe(input.summary)],
    });
  }

  if (Array.isArray(input.facts) && input.facts.length > 0) {
    sections.push({
      heading: '二、已整理案件事实要点',
      table: {
        columns: ['事实维度', '当前记录内容'],
        columnWidthsPct: [28, 72],
        rows: input.facts.map((f) => [safe(f.label) || '事实项', safe(f.value) || '待补充']),
      },
    });
  }

  sections.push({
    heading: '证据台账清单',
    table: {
      columns: ['序号', '证据名称', '状态', '拟证明目的', '备忘说明'],
      columnWidthsPct: [8, 24, 10, 30, 28],
      rows:
        input.evidence.length > 0
          ? input.evidence.map((item, idx) => [
              String(idx + 1),
              safe(item.name) || '未命名证据',
              item.status === 'collected' ? '已备齐' : '待补齐',
              safe(item.purpose) || '待填写',
              safe(item.notes) || '—',
            ])
          : [['—', '暂无登记证据项', '—', '—', '—']],
    },
  });

  sections.push({
    heading: '事件时间线',
    table: {
      columns: ['发生日期', '事件标题', '核对状态', '经过与说明'],
      columnWidthsPct: [16, 26, 14, 44],
      rows:
        input.timeline.length > 0
          ? input.timeline.map((item) => [
              item.happened_on ? safe(item.happened_on) : '日期未知',
              safe(item.title) || '未命名事件',
              item.confirmed ? '本人已核对' : '待核对',
              safe(item.notes) || '—',
            ])
          : [['—', '暂无时间线记录', '—', '—']],
    },
  });

  sections.push({
    heading: '主张与证据对照矩阵',
    table: {
      columns: ['序号', '核心主张', '关联证据及定位', '证据缺口与补强说明'],
      columnWidthsPct: [8, 26, 36, 30],
      rows:
        input.claims.length > 0
          ? input.claims.map((item, idx) => [
              String(idx + 1),
              safe(item.title) || '未命名主张',
              safe(item.linksSummary) || '暂未关联证据',
              safe(item.gaps) || '—',
            ])
          : [['—', '暂无登记主张', '—', '—']],
    },
  });

  sections.push({
    heading: '办理节点与期限提醒',
    table: {
      columns: ['提醒日期', '提醒事项', '完成状态'],
      columnWidthsPct: [20, 62, 18],
      rows:
        input.reminders.length > 0
          ? input.reminders.map((item) => [
              safe(item.date) || '—',
              safe(item.title) || '未命名提醒',
              item.done ? '已完成' : '待办理',
            ])
          : [['—', '暂无办理提醒', '—']],
    },
  });

  return {
    title,
    subtitle,
    notice,
    sections,
    disclaimer:
      input.disclaimer ||
      '声明：本交接材料包由案件办理工作台整理导出，所列台账、时间线与提醒仅反映当事人当前自行整理进度，不构成律师正式法律意见或法院认定的客观事实。',
  };
}

function formatBattlePackGeneratedAt(iso: string): string {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString('zh-CN');
}

function formatRedactionSummaryLine(pack: BattlePackResponse): string {
  const s = pack.redaction_summary;
  const total =
    s.phone_matches + s.national_id_matches + s.email_matches + s.bank_card_matches;
  if (!pack.redacted) {
    return total > 0
      ? `未启用自动脱敏（检测到潜在敏感信息：手机号 ${s.phone_matches} 处、身份证号 ${s.national_id_matches} 处、邮箱 ${s.email_matches} 处、银行卡号 ${s.bank_card_matches} 处，发送前请人工核对）`
      : '未启用自动脱敏（未检测到常见手机号/身份证号/邮箱/银行卡号）';
  }
  if (total === 0) {
    return '已启用自动脱敏（未检出需隐匿的手机号、身份证号、邮箱或银行卡号）';
  }
  return `已启用自动脱敏（手机号 ${s.phone_matches} 处、身份证号 ${s.national_id_matches} 处、邮箱 ${s.email_matches} 处、银行卡号 ${s.bank_card_matches} 处）`;
}

/**
 * Converts a Case Battle Pack response into a structured OOXML Word (.docx) spec
 * ready for createStructuredTableDocx / buildStructuredTableDocxBlob.
 * Honors S0-3 compliance by setting aiGenerated strictly to Boolean(pack.has_ai_content).
 */
export function buildBattlePackDocxSpec(pack: BattlePackResponse): StructuredTableDocxSpec {
  const caseTitle = (pack.case_title || '').trim() || '本案维权';
  const title = `${caseTitle} — 维权作战包`;
  const generatedText = formatBattlePackGeneratedAt(pack.generated_at);
  const thresholdText =
    typeof pack.small_claim_threshold_yuan === 'number' && Number.isFinite(pack.small_claim_threshold_yuan)
      ? ` · 当地小额诉讼参考门槛约 ${pack.small_claim_threshold_yuan.toLocaleString('zh-CN')} 元`
      : '';
  const subtitle = `场景：${pack.effective_scenario_label} · 地区：${pack.jurisdiction_label || '全国通用参考'}${thresholdText} · 生成时间：${generatedText}`;

  const noticeParts: string[] = [
    formatRedactionSummaryLine(pack),
    `快照指纹：${pack.snapshot_fingerprint}（工作台版本 r${pack.workbench_revision}）`,
  ];
  if (pack.has_ai_content && pack.ai_disclosure) {
    noticeParts.push(pack.ai_disclosure);
  }
  const notice = noticeParts.join('；');

  const sections: StructuredDocxSection[] = [];

  // 1. Case Snapshot Overview
  const overviewRows: string[][] = [
    ['案件名称', caseTitle],
    [
      '维权场景',
      pack.requested_scenario === 'auto'
        ? `${pack.effective_scenario_label}（自动识别）`
        : `${pack.effective_scenario_label}（手动切换；自动识别为：${pack.detected_scenario_label}）`,
    ],
    [
      '属地与小额诉讼参考门槛',
      typeof pack.small_claim_threshold_yuan === 'number' && Number.isFinite(pack.small_claim_threshold_yuan)
        ? `${pack.jurisdiction_label}（约 ${pack.small_claim_threshold_yuan.toLocaleString('zh-CN')} 元）`
        : pack.jurisdiction_label || '全国通用参考（未指定省市）',
    ],
    ['证据完整度参考评分', `${pack.evidence_audit.score} / 100（${pack.evidence_audit.grade_label}）`],
    ['已归档材料概览', `已确认事实 ${pack.confirmed_facts.length} 项 · 编号证据 ${pack.chronology_index.evidence_catalog.length} 项 · 时间线 ${pack.chronology_index.timeline.length} 条 · 绑定附件 ${pack.bound_attachments.length} 份 · 文书版本 ${pack.document_versions_count} 份`],
    ['隐私脱敏状态', formatRedactionSummaryLine(pack)],
    ['快照指纹与生成时间', `${pack.snapshot_fingerprint}（${generatedText}）`],
  ];

  sections.push({
    heading: '一、案情快照总览',
    table: {
      columns: ['项目', '本案快照内容'],
      columnWidthsPct: [28, 72],
      rows: overviewRows,
    },
  });

  if (pack.confirmed_facts.length > 0) {
    sections.push({
      heading: '已确认核心案件事实',
      table: {
        columns: ['事实维度', '已确认内容'],
        columnWidthsPct: [30, 70],
        rows: pack.confirmed_facts.map((fact) => [fact.label || fact.key, fact.display_value || '—']),
      },
    });
  }

  // 2. Evidence Audit & Priority Gaps
  const auditParagraphs: string[] = [
    `综合评分：${pack.evidence_audit.score}/100 · 评级：${pack.evidence_audit.grade_label}（必备要件已备 ${pack.evidence_audit.required_present}/${pack.evidence_audit.required_total}，缺口 ${pack.evidence_audit.missing_required_count} 项）`,
    pack.evidence_audit.summary,
  ];
  if (pack.evidence_audit.top_gaps.length > 0) {
    auditParagraphs.push('优先补证缺口：');
    pack.evidence_audit.top_gaps.forEach((gap, idx) => {
      auditParagraphs.push(`${idx + 1}. ${gap}`);
    });
  }

  const auditStatusLabel: Record<string, string> = {
    present: '已备',
    partial: '待完善',
    missing: '缺失',
  };

  sections.push({
    heading: '二、证据链完整度体检与缺口明细',
    paragraphs: auditParagraphs,
    table: {
      columns: ['要件名称', '重要度', '状态', '已匹配本案证据', '证明目的与补证建议'],
      columnWidthsPct: [22, 10, 10, 22, 36],
      rows:
        pack.evidence_audit.items.length > 0
          ? pack.evidence_audit.items.map((item) => [
              `${item.title}（权重 ${item.weight}%）`,
              item.importance === 'required' ? '必备' : '建议',
              auditStatusLabel[item.status] || item.status,
              item.matched_evidence.length > 0 ? item.matched_evidence.join('\n') : '暂未匹配',
              `证明目的：${item.proof_purpose}\n建议：${item.gap_advice}`,
            ])
          : [['暂无要件清单', '—', '—', '—', '—']],
    },
  });

  // 3. Chronology Timeline
  sections.push({
    heading: '三、事件时间线',
    table: {
      columns: ['发生日期', '事件标题', '核对状态', '经过与关联证据'],
      columnWidthsPct: [16, 26, 12, 46],
      rows:
        pack.chronology_index.timeline.length > 0
          ? pack.chronology_index.timeline.map((item) => {
              const detailParts: string[] = [];
              if (item.notes) detailParts.push(item.notes);
              if (item.linked_evidence_labels.length > 0) {
                detailParts.push(`关联证据：${item.linked_evidence_labels.join('；')}`);
              }
              return [
                item.date_label || item.happened_on || '日期待补',
                item.title || '未命名事件',
                item.confirmed ? '本人已核对' : '待核对',
                detailParts.join('\n') || '—',
              ];
            })
          : [['—', '暂无时间线记录', '—', '可在办理工作台「事件时间线」补充关键日期与经过。']],
    },
  });

  // 4. Numbered Evidence Catalog
  sections.push({
    heading: '四、编号证据目录',
    table: {
      columns: ['编号', '证据名称', '状态', '证明目的', '关联主张与备注'],
      columnWidthsPct: [10, 24, 12, 28, 26],
      rows:
        pack.chronology_index.evidence_catalog.length > 0
          ? pack.chronology_index.evidence_catalog.map((item) => {
              const extraParts: string[] = [];
              if (item.linked_claims.length > 0) {
                extraParts.push(
                  '关联主张：' +
                    item.linked_claims
                      .map((c) =>
                        c.locator
                          ? `[${c.relation_label}] ${c.claim_title}（${c.locator}）`
                          : `[${c.relation_label}] ${c.claim_title}`
                      )
                      .join('；')
                );
              }
              if (item.notes) extraParts.push(item.notes);
              return [
                item.index_label,
                item.name || '未命名证据',
                item.status_label || item.status,
                item.purpose || '待补充证明目的',
                extraParts.join('\n') || '—',
              ];
            })
          : [['—', '暂无登记证据或绑定附件', '—', '—', '可在办理工作台「证据台账」登记证据并关联附件。']],
    },
  });

  // 5. Official Platform Filing Checklists
  if (pack.filing_checklists.length > 0) {
    pack.filing_checklists.forEach((platform, pIdx) => {
      const platformHeading =
        pIdx === 0
          ? `五、官方平台逐栏填报清单 — ${platform.platform_name}${platform.recommended ? '（主推渠道）' : ''}`
          : `官方平台逐栏填报清单（备选 ${pIdx + 1}）— ${platform.platform_name}${platform.recommended ? '（主推渠道）' : ''}`;
      const platformParagraphs: string[] = [
        `官方入口：${platform.official_entry}`,
        `适用说明：${platform.applicable_note}`,
      ];
      if (platform.pre_submit_checks.length > 0) {
        platformParagraphs.push(
          '提交前核对清单：\n' + platform.pre_submit_checks.map((c, i) => `${i + 1}. ${c}`).join('\n')
        );
      }
      if (platform.citations.length > 0) {
        platformParagraphs.push(
          '参考法条依据：\n' + platform.citations.map(
            (c) => `- ${c.ref}：${c.summary}\n${formatBattlePackCitationMetadata(pack.citation_metadata?.[c.ref])}`,
          ).join('\n')
        );
      }
      sections.push({
        heading: platformHeading,
        paragraphs: platformParagraphs,
        table: {
          columns: ['官方栏位', '属性/字数', '预填内容（可逐栏复制）', '防踩坑填写提示'],
          columnWidthsPct: [18, 12, 46, 24],
          rows: platform.fields.map((field) => [
            field.label,
            `${field.required ? '必填' : '选填'}\n${field.char_count}/${field.char_limit}字${field.over_limit ? '\n（超限需精简）' : ''}`,
            field.value,
            field.fill_tip || '—',
          ]),
        },
      });
    });
  }

  // 6. Communication Summary & Latest Document Snapshot
  const comm = pack.documents_and_rebuttals.communication_summary;
  const docParagraphs: string[] = [
    comm.title,
    ...comm.key_points.map((pt, idx) => `${idx + 1}. ${pt}`),
    `书面催告参考段落：\n${comm.draft_snippet}`,
  ];
  const latestDoc = pack.documents_and_rebuttals.latest_version;
  if (latestDoc) {
    docParagraphs.push(
      `最新已保存文书快照：${latestDoc.title}（保存时间：${formatBattlePackGeneratedAt(latestDoc.created_at)}）`
    );
    if (latestDoc.missing_fields.length > 0) {
      docParagraphs.push(`待补核对项：${latestDoc.missing_fields.join('；')}`);
    }
    docParagraphs.push(latestDoc.body);
  }
  sections.push({
    heading: '六、配套文书快照与书面协商要点',
    paragraphs: docParagraphs,
  });

  // 7. Three-tier Rebuttal Scripts
  sections.push({
    heading: '七、三阶推诿话术反制包',
    table: {
      columns: ['常见推诿话术', '法律漏洞与避坑警示', '三阶应对参考话术'],
      columnWidthsPct: [22, 28, 50],
      rows:
        pack.documents_and_rebuttals.rebuttals.length > 0
          ? pack.documents_and_rebuttals.rebuttals.map((card) => {
              const flawAndTrap = [
                `法律漏洞：${card.legal_flaw}`,
                `避坑警示：${card.trap_warning}`,
                card.citations.length > 0 ? `参考法条：${card.citations.join('、')}` : '',
              ]
                .filter(Boolean)
                .join('\n');
              const tiered = [
                `【温和提醒】${card.scripts.mild}`,
                `【依法施压】${card.scripts.firm}`,
                `【升级告知】${card.scripts.ultimatum}`,
              ].join('\n');
              return [`[${card.category_label}] ${card.objection_quote}`, flawAndTrap, tiered];
            })
          : [['暂无匹配话术', '—', '—']],
    },
  });

  const rebuttalRefs = new Set(pack.documents_and_rebuttals.rebuttals.flatMap((card) => card.citations));
  if (rebuttalRefs.size > 0) {
    sections.push({
      heading: '反制卡参考法条',
      paragraphs: Array.from(rebuttalRefs, (ref) =>
        `${ref}\n${formatBattlePackCitationMetadata(pack.citation_metadata?.[ref])}`,
      ),
    });
  }

  return {
    aiGenerated: Boolean(pack.has_ai_content),
    title,
    subtitle,
    notice,
    sections,
    disclaimer:
      pack.disclaimer ||
      '本维权作战包及官方平台逐栏填报清单仅用于整理本案已确认事实、证据目录与辅助填报，不构成律师代理意见。',
  };
}
