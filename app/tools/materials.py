"""Extract verifiable text clues, without interpreting legal consequences."""
import re
from datetime import date

from fastapi import HTTPException

from app.tools.schemas import clean_text

DATE = re.compile(r'(?<!\d)(\d{4})(?:年(\d{1,2})月(\d{1,2})日|-(\d{1,2})-(\d{1,2})|/(\d{1,2})/(\d{1,2}))(?!\d)')
AMOUNT = re.compile(r'(?<![\d.,+\-−])[+\-−]?(?:人民币\s*|[¥￥]\s*)?[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?\s*(?:万|千)?元(?![\d.])')
CLAUSE = re.compile(r'概不退款|不予退款|自动续费|最终解释权|单方变更|不承担责任')
NOTICE = '本地规则仅整理文字线索，不判断条款违法、无效或案件胜负；段落编号来自已确认文本，不是 PDF 页码，请核对原件。'


def review_sources(sources: list[dict]) -> dict:
    if sum(len(s['text']) for s in sources) > 12000:
        raise HTTPException(422, detail={'code': 'material_review_limit', 'message': '材料合计不得超过12000字'})
    count = 0
    result = []
    for source in sources:
        try:
            text = clean_text(source['text'])
        except ValueError:
            raise HTTPException(422, detail={'code': 'material_review_limit', 'message': '请移除材料中的控制字符或疑似访问凭据'}) from None
        paragraphs = [{'index': i, 'text': line.strip()} for i, line in enumerate(
            (line for line in text.splitlines() if line.strip()), start=1)]
        count += len(paragraphs)
        if not paragraphs or count > 500:
            raise HTTPException(422, detail={'code': 'material_review_limit', 'message': '材料需有正文，且合计不超过500个非空段落'})
        hits, checks = [], []
        for paragraph in paragraphs:
            for match in DATE.finditer(paragraph['text']):
                groups = match.groups()
                month, day = next((int(groups[i]), int(groups[i + 1])) for i in (1, 3, 5) if groups[i])
                try:
                    date(int(groups[0]), month, day)
                except ValueError:
                    continue
                hits.append(dict(kind='date', label='日期线索', excerpt=match.group(), paragraph_index=paragraph['index']))
            for regex, kind, label in ((AMOUNT, 'amount', '金额线索'), (CLAUSE, 'clause', '待核对条款')):
                for match in regex.finditer(paragraph['text']):
                    hit = dict(kind=kind, label=label, excerpt=match.group(), paragraph_index=paragraph['index'])
                    hits.append(hit)
                    if kind == 'clause':
                        checks.append(dict(code='clause_to_check', label=label,
                                           message='请结合完整条款、签署过程和原件核对；此线索不代表违法或无效。',
                                           paragraph_index=paragraph['index'], excerpt=match.group()))
        for kind, label in (('date', '明确日期'), ('amount', '明确金额')):
            if not any(h['kind'] == kind for h in hits):
                checks.append(dict(code=f'no_{kind}_detected', label=f'未检出{label}',
                                   message='当前规则未检出该类文字，请人工核对原件；这不代表原件缺失或产生法律后果。',
                                   paragraph_index=None, excerpt=None))
        result.append({key: source[key] for key in ('source_id', 'attachment_id', 'name', 'origin')}
                      | dict(paragraphs=paragraphs, hits=hits, checks=checks))
    outline = [dict(number=i, source_id=s['source_id'], name=s['name'], description='证明事项待填写，请结合原件核对。')
               for i, s in enumerate(result, start=1)]
    return dict(mode='local_review', notice=NOTICE, source_count=len(result), sources=result, evidence_outline=outline)
