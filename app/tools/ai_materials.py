"""Prepare immutable paragraphs and assemble model prose with trusted quotes."""
from app.providers.material_analysis import MaterialAnalysisPacket, validate_material_analysis
from app.tools.materials import review_sources
from app.tools.schemas import clean_text
from fastapi import HTTPException


def prepare_material_analysis(sources, *, task, focus='', statutes=()):
    try:
        for source in sources:
            clean_text(source['name'], multiline=False)
    except ValueError:
        raise HTTPException(422, detail={'code':'material_name_invalid','message':'材料名称包含不适合发送的内容，请重命名文件后重试'}) from None
    local = review_sources(sources)
    packet = MaterialAnalysisPacket(task=task, focus=focus, statutes=list(statutes), sources=[
        dict(source_id=s['source_id'], name=s['name'], paragraphs=s['paragraphs']) for s in local['sources']])
    return packet, local


def build_analysis_response(local, composition, packet):
    prose = validate_material_analysis(composition.model_dump_json(exclude={'usage'}), packet)
    paragraphs = {s.source_id: {p.index: p.text for p in s.paragraphs} for s in packet.sources}
    laws = {s.ref: s.model_dump() for s in packet.statutes}
    findings = [dict(source_id=f.source_id, paragraph=f.paragraph, quote=paragraphs[f.source_id][f.paragraph],
                     kind=f.kind, title=f.title, explanation=f.explanation, question=f.question,
                     suggestion=f.suggestion, statutes=[laws[ref] for ref in f.statute_refs]) for f in prose.findings]
    common = dict(analysis_mode='ai', summary=prose.summary, next_steps=prose.next_steps,
        notice='AI按本次材料整理，请对照引用原文核对；问题、拟证明事项和修改建议不代表事实认定或确定法律结论。',
        law_notice=('参考法条来自本地已收录文本，是否适用于本案仍需结合完整事实核对。'
                    if packet.statutes else '当前未提供足够匹配的法条依据；本次仅作材料分析，不据此断定违法、无效或应赔金额。'))
    if packet.task == 'contracts':
        return dict(**common, sources=[dict(source_id=s['source_id'], name=s['name'], findings=[
            {**{k:v for k,v in f.items() if k not in {'source_id','title'}}, 'issue':f['title']}
            for f in findings if f['source_id']==s['source_id']]) for s in local['sources']])
    descriptions = {s.source_id:s for s in prose.sources}
    return {**local, **common, 'findings':findings, 'evidence_outline':[
        dict(number=i, source_id=s['source_id'], name=descriptions[s['source_id']].title,
             description=descriptions[s['source_id']].purpose) for i,s in enumerate(local['sources'],1)]}
