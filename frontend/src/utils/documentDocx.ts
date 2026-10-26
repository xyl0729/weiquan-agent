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
export function createDocumentDocx(title: string, body: string): Uint8Array {
  if (typeof body !== 'string' || !body.trim()) {
    throw new Error('文书正文不可为空，请先填写或起草正文内容后再导出。');
  }

  const cleanTitle = (title || '').trim() || '维权文书';
  const sanitizedTitle = sanitizeXmlText(cleanTitle);
  const escapedTitle = escapeXml(sanitizedTitle);

  const sanitizedBody = sanitizeXmlText(body);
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

  const encoder = new TextEncoder();
  const entries: ZipEntry[] = [
    { name: '[Content_Types].xml', data: encoder.encode(CONTENT_TYPES_XML) },
    { name: '_rels/.rels', data: encoder.encode(ROOT_RELS_XML) },
    { name: 'word/document.xml', data: encoder.encode(documentXml) },
    { name: 'word/styles.xml', data: encoder.encode(STYLES_XML) },
    { name: 'word/_rels/document.xml.rels', data: encoder.encode(DOCUMENT_RELS_XML) },
  ];

  return createStoredZip(entries);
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
export function downloadDocumentDocx(title: string, body: string, customFilename?: string): string {
  const bytes = createDocumentDocx(title, body);
  const filename = customFilename || generateSafeDocxFilename('legal-document');

  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return filename;
  }

  const blob = new Blob([bytes as any], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  setTimeout(() => URL.revokeObjectURL(url), 1000);

  return filename;
}
