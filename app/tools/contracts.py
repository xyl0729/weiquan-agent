"""Traceable local contract checklist, never an automatic validity judgment."""
import re
from app.tools.materials import review_sources

RULES = (
    (r'概不退款|不予退款|一律不退|不得退款', '退款条件过于绝对', '是否区分未履行、经营者违约、消费者自身原因等不同情况？',
     '建议明确各类解除或退款情形、已实际履行部分的结算依据、退款期限及争议处理方式。'),
    (r'最终解释权|单方解释', '解释权单方保留', '双方对条款理解不一致时如何协商，是否保留依法解决争议的渠道？',
     '建议改为：双方按合同目的和交易习惯协商解释，无法协商时依约定的合法争议解决渠道处理。'),
    (r'不承担(?:任何)?责任|一概免责|免责', '责任排除范围待核对', '免责是否包含自身过错、人身损害或故意及重大过失造成的损失？',
     '建议列明具体责任范围和除外情形，删除一概免责表述，分别约定各方违约后的处理方式。'),
    (r'单方变更|随时调整|随时修改', '单方变更条件不清', '变更是否须双方同意，重大变化时另一方能否退出或结算？',
     '建议明确变更事由、通知期限及双方书面确认程序，对无法达成一致时的退出和结算作出约定。'),
    (r'自动续费|自动续约', '自动续约与取消流程待核对', '是否有清楚的确认、扣费前提醒和便捷取消途径？',
     '建议写明续期长度、金额、提醒方式、取消路径及取消生效时间，并核对实际订购页面与提醒记录。'),
)


def review_contract(sources):
    # Reuse the same bounded, cleaned source/paragraph boundary as material review.
    review_sources(sources)
    result = []
    for source in sources:
        paragraphs = [line.strip() for line in source['text'].splitlines() if line.strip()]
        findings = []
        for index, text in enumerate(paragraphs, 1):
            for pattern, issue, question, suggestion in RULES:
                if re.search(pattern, text):
                    findings.append(dict(paragraph=index, quote=text, issue=issue, question=question, suggestion=suggestion))
        result.append(dict(source_id=source['source_id'], name=source['name'], findings=findings))
    return dict(notice='本地规则审查清单仅覆盖退款、免责、单方变更、解释权和自动续约等常见表述；未命中不代表无风险。段落来自已确认文字，不是PDF页码；问题和建议不代表条款违法、无效或已完成专业法律审查。', sources=result)
