"""A public catalog of executable workflows, not a simulated marketplace."""
from fastapi import APIRouter

router = APIRouter(prefix='/api/skills', tags=['skills'])


@router.get('')
def skills():
    return {'version': 1, 'skills': [
        dict(id='material-crosscheck', title='多材料交叉核对', description='对照合同、转账与聊天中的差异和证据缺口，逐项查看原文出处。', category='材料分析', action='crosscheck', requires_ai=True),
        dict(id='material-review', title='材料审阅', description='梳理材料事实、证据用途和待核对问题。', category='材料分析', action='materials', requires_ai=False),
        dict(id='contract-review', title='合同约定审查', description='查看具体约定和履约分歧，整理核对问题与修改建议。', category='材料分析', action='contracts', requires_ai=False),
        dict(id='document-drafting', title='文书起草', description='根据实际经过和诉求起草退款、催款、投诉申请或情况说明。', category='文书沟通', action='documents', requires_ai=False),
        dict(id='law-search', title='法规查询', description='检索本地已收录的法规与条文，并核对官方出处。', category='法律查询', action='laws', requires_ai=False),
        dict(id='timeline', title='事件时间线', description='把零散经过整理成有原文出处的事件表，标出不明时间和待核对事项。', category='材料分析', action='timeline', requires_ai=True),
        dict(id='issues', title='争议焦点提炼', description='梳理各方说法、真正需要解决的问题和待核实事实。', category='争议处理', action='issues', requires_ai=True),
        dict(id='evidence-gaps', title='证据缺口检查', description='对照诉求查看已有线索、缺少的材料及拟证明目的。', category='争议处理', action='evidence-gaps', requires_ai=True),
        dict(id='reply-analysis', title='对方答复分析', description='逐项拆解对方的回复，整理核对问题、回应方向与所需证据。', category='文书沟通', action='reply-analysis', requires_ai=True),
        dict(id='document-comparison', title='文书版本对比', description='逐行查看合同、协议或草稿前后新增、删除和修改的原文。', category='材料分析', action='comparison', requires_ai=False),
        dict(id='negotiation', title='协商沟通准备', description='根据实际材料准备沟通议题、核对问题和可编辑消息，逐项查看原文依据。', category='文书沟通', action='negotiation', requires_ai=True),
    ]}
