"""Fixed, read-only CSV exports of a single validated workbench snapshot."""
import csv
from io import BytesIO, StringIO
import re
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException


def safe_cell(value: str) -> str:
    """Keep spreadsheet applications from treating user text as formulas."""
    text = str(value)
    if text.startswith(('\t', '\r', '\n')) or re.match(r'^[\ufeff\s]*[=+\-@＝＋－＠]', text):
        return "'" + text
    return text


def _csv_bytes(headers, rows, text_filter):
    output = StringIO(newline='')
    writer = csv.writer(output, lineterminator='\r\n', quoting=csv.QUOTE_ALL)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([safe_cell(text_filter('' if value is None else str(value))) for value in row])
    return output.getvalue().encode('utf-8-sig')


def build_table_archive(state, *, session_id: str, redacted: bool, text_filter) -> bytes:
    evidence = state['evidence']
    numbers = {item['id']: str(i) for i, item in enumerate(evidence, 1)}
    names = {item['id']: item['name'] for item in evidence}
    evidence_rows = [[i, item['name'], item['purpose'], '已备' if item['status'] == 'collected' else '待补',
                      '已关联当前案件材料' if item['attachment_id'] else '仅文字记录，未关联原件', item['notes']]
                     for i, item in enumerate(evidence, 1)]
    timeline_rows = []
    for i, item in enumerate(sorted(state['timeline'], key=lambda x: (x['happened_on'] is None, x['happened_on'] or '', x['id'])), 1):
        timeline_rows.append([i, item['happened_on'], item['title'], '本人已核对' if item['confirmed'] else '待核对',
                              '\n'.join(numbers[eid] for eid in item['evidence_ids']),
                              '\n'.join(names[eid] for eid in item['evidence_ids']), item['notes']])
    claim_rows = []
    labels = {'supports': '支持', 'opposes': '反驳', 'related': '仅相关'}
    for i, item in enumerate(state['claims'], 1):
        if not item['links']:
            claim_rows.append([i, item['title'], item['gaps'], '', '', '', ''])
        for link in item['links']:
            eid = link['evidence_id']
            claim_rows.append([i, item['title'], item['gaps'], numbers[eid], names[eid], labels[link['relation']], link['locator']])
    content = {
        '证据台账.csv': _csv_bytes(['序号', '证据名称', '拟证明事项', '准备状态', '原件关联', '备注'], evidence_rows, text_filter),
        '事件时间线.csv': _csv_bytes(['序号', '日期', '事件标题', '核对状态', '关联证据序号', '关联证据名称', '经过备注'], timeline_rows, text_filter),
        '主张证据关联.csv': _csv_bytes(['主张序号', '主张标题', '待补缺口', '证据序号', '证据名称', '关联关系', '页码或段落定位'], claim_rows, text_filter),
    }
    readme = '\r\n'.join([
        '案件工作台表格', f'案件记录编号：{session_id}', f"工作台版本：{state['revision']}",
        f"对应咨询轮次：{state['latest_turn_id']}", f"脱敏：{'开启' if redacted else '关闭'}", '',
        '仅包含本次读取时已保存的证据台账、事件时间线、主张与证据关联；不含材料原件、对话全文、未发送材料或文书正文。',
        '证据序号只在本包内对应；一项主张有多条证据时分行，无证据的主张也保留一行。空日期表示用户未填写。',
        '本人核对、支持/反驳/相关均为用户个人整理，不代表司法认定、证据真实性或法律结论。',
        'CSV使用UTF-8 BOM和标准引号，可导入Excel/WPS；双引号、逗号、原文换行会保留。',
        '为防止公式执行，可能被表格软件当作公式的文本前加单引号；这不会更改系统保存的原始记录。',
        '本包不包含计算公式；请按文本导入。部分表格软件另存并重新打开CSV时可能改变转义方式，不能依赖CSV转义保护后续编辑生成的文件。',
        ('已按常见模式隐藏手机号、身份证号和邮箱；不能识别所有敏感信息，请另行检查姓名、地址、账号等。'
         if redacted else '本次未自动隐藏个人信息，请核对接收人和用途，并检查全部文件。'), '',
    ])
    content['使用说明.txt'] = readme.encode('utf-8')
    output = BytesIO()
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
        for name, data in content.items():
            archive.writestr(name, data)
    result = output.getvalue()
    if len(result) > 5 * 1024 * 1024:
        raise HTTPException(413, detail={'code': 'table_export_too_large', 'message': '表格包过大，请精简已保存记录后重试'})
    return result
