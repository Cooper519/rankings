"""公开硕士项目与人工审核共用的保守排除规则；原始证据始终保留。"""
from __future__ import annotations

import re


# 这两组登记校址与院校身份冲突。只隔离对应的 ID 与网址组合，
# 英国纽卡斯尔大学及帕多瓦大学各自正确校包仍可使用同一网址。
CONFLICTING_HOMEPAGES = {
    "u_university_of_newcastle": "https://www.ncl.ac.uk/",
    "u_istituto_superiore_sanita": "https://www.unipd.it/en",
}


# 仅匹配明确的页面标题，不因来源 URL 含 admissions、栏目标签或缩写 MFA 就删除项目。
_INFO = re.compile(
    r"(?:vpn with mfa(?: \(test operation\))?|(?:for students: )?instructions for setting up mfa|"
    r"mfa general information|ccna|site ?map|faqs?|index en|general information|"
    r"bachelor master transition|organizzare gli studi bachelor e master|"
    r"bachelors and masters studies (?:university tartu|estonian)|"
    r"masters? preparation programme|masters degree courses second level|"
    r"postgraduate finances explained|why study a (?:masters in the uk|postgraduate qualification)|"
    r"continue your education|our social program|study in english|"
    r"how (?:and when )?to apply|applying(?: to essex)?|instructions for online application form|"
    r"admissions?(?: (?:announcement|information|process and selection procedure|et inscriptions?|"
    r"commitee|to (?:an advanced|the first subject specific) semester masters program))?|"
    r"admission to pg .+ programmes for .+ session|cancellation of admission|application admission enrollment|"
    r"application to master programmes|masters? admission|master application deadline reminder|"
    r"mba admission \d{4}|mba admissions? requirements|admissions to the mba program|"
    r"eligibility(?: criteria)?|entry requirements|entrance exams|key dates|dates to remember|"
    r"researchers teaching on the master['’]s programme in .+|bachelor and single cycle master degree|"
    r"autres formations internationales|double diplomes|les etudes luniversite|regime special detudes|"
    r"(?:university )?calendar|program contacts|programs of study|graduate degree programmes|"
    r"(?:accelerated |specialising )?master(?:['’]?s)?[ +]program(?:me)?s?|masters degree|masters at a glance|"
    r"masters placement year faqs|postgraduate (?:applications|january courses|study|degree)|"
    r"(?:international )?(?:fees|funding)|fees and funding|fee structure \(ms\)|"
    r"programs and tuition fees|contract and tuition payment|financial aid(?: and student loans)?|"
    r"(?:.* )?(?:scholarships?|studentships?|bursar(?:y|ies))|(?:masters|doctoral) loan|"
    r"open days study advisory|academic affairs|(?:administrative|course) registration|"
    r"enrollment(?: procedure)?|student card|procedure changing preferred first name|"
    r"international (?:students?|student (?:groups|safety)|applications|non degree)|"
    r"study abroad and international students|overseas student health cover \(oshc\)|"
    r"hear from our postgraduate students|meet our postgraduate alumni|meet the services|"
    r"prospective students|our campuses|teaching staff|welcome programme|"
    r"information on data protection|processing of personal data|cross enrolment of .+ courses for .+ students|"
    r"graduation procedures phd masters degrees|transitioning from a bachelors to a masters program)"
)

# 名称中同时出现硕士与其他学位时保留，避免排除本硕或硕博联读。BPhil、BCL 等有歧义者不猜测。
_MASTER = re.compile(
    r"\b(?:masters?|m\.?\s*(?:s\.?c|a|s|eng|ba|fa|phil|ed|ph|tech|res|arch|sw|des)|llm)\b|硕士|本硕|硕博"
)
_NON_MASTER = re.compile(
    r"\b(?:bachelors?|undergraduate|doctoral|doctorate|ph\.?\s?d|juris doctor|doctor of|"
    r"(?:post)?graduate (?:certificate|diploma)|(?:professional|higher) diploma)\b|"
    r"^(?:ba|bsc|beng|bds|bm bch|bmbs|bvm&s|bvmsci|bvsc|llb|mbbs|mbchb|mdcm|"
    r"jd|md|edd|dds|dmd|dvm|pharmd)\b|\bllb$"
)


def exclusion_reason(title: str, url: str = "") -> str:
    """只排除有确定反证的名称；无反证不代表已核验。"""
    name = " ".join(title.casefold().split())
    name = re.sub(r"\s*\(catalog(?:ue)? listing\)$", "", name)
    # 教师简介中列出的硕士是教师本人的学历，不能当作招生项目。
    if (_INFO.fullmatch(name) or "/faculty/profile/" in url
            or (name.startswith("school ") and "/postgraduate/school-" in url)):
        return "excluded_information_page"
    # 这些导航标题本身可能是学科名称，必须有本科或事务页路径佐证。
    if ((name in ("apprentissage", "sorienter") and "/formation/" in url)
            or (name in ("international dual degrees", "international mobility") and "/bachelor-degree/" in url)
            or (name == "data protection" and "/statutory-legal-policies/" in url)
            or (name == "work methods" and "/academic-affairs/" in url)):
        return "excluded_information_page"
    if not _MASTER.search(name):
        if _NON_MASTER.search(name):
            return "excluded_non_master"
        if name.startswith(("graduate school of ", "school of ")):
            return "excluded_information_page"
    return ""
