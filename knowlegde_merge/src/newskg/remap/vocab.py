"""重映射使用的 Schema.org 词表。

实体类、静态关系属性与动作类全部使用 Schema.org 现有术语；动作关系需要把
边重化为 Action 节点，动作类取自 Schema.org 的 Action 继承体系。
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA = "https://schema.org/"


@dataclass(frozen=True)
class Term:
    name: str
    uri: str
    definition: str

    @property
    def compact(self) -> str:
        return f"schema:{self.name}"


def _term(name: str, definition: str) -> Term:
    return Term(name=name, uri=f"{SCHEMA}{name}", definition=definition)


ENTITY_TYPES: tuple[Term, ...] = (
    _term("Person", "具体个人，如王昆、蒂姆·库克；泛称“记者、用户、医生”不是 Person。"),
    _term("Organization", "其他组织或未细分组织，如联盟、基金会、协会、研究院、实验室；不确定是否营利性公司时使用它。"),
    _term("Corporation", "以营利为目的的公司、企业或企业集团，如苹果、腾讯、比亚迪。"),
    _term("GovernmentOrganization", "政府机关、监管部门和其他政府部门，如国家发展改革委、科技部、中国地震局。"),
    _term("EducationalOrganization", "大学、学院、学校等教育机构，如清华大学。"),
    _term("NewsMediaOrganization", "报纸、通讯社、新闻网站、广播电视等媒体机构，如中新网、新浪财经、爱范儿。"),
    _term("Project", "有组织、有目标的计划、项目、工程、活动方案；不一定是科研项目。"),
    _term("ResearchProject", "明确属于科学研究、技术攻关或试验开发的项目。"),
    _term("Place", "未细分的场所、地理区域、道路、航线、线路、站点网络等空间对象。"),
    _term("AdministrativeArea", "国家、省、市、区、县、乡镇等行政区划或行政区域。"),
    _term("CivicStructure", "具体公共设施、场馆、车站、机场、桥、园区、建筑等建成设施；如国家会展中心、车站。"),
    _term("Product", "具体产品、材料、硬件、设备或其他物品，作为个体或类别出现且不是型号名称。"),
    _term("ProductModel", "有名称的产品型号、系列或品牌机型，如 iPhone、Seedream 5.5、千里。"),
    _term("SoftwareApplication", "软件、App、客户端、软件平台或开发框架，如微信、WorkBuddy、元宝搜索。"),
    _term("Service", "业务、服务或服务项目，如号码保护服务、算力服务、云服务。"),
    _term("FinancialProduct", "股票、基金、债券、普通股等金融工具或金融产品。"),
    _term("CreativeWork", "报告、白皮书、文章、书、方案、标准、规划设计等作品或文本内容。"),
    _term("Legislation", "法律、法规、政策措施、行政通知、办法、规定等规范性文件。"),
    _term("Event", "会议、展会、赛事、论坛、峰会、开幕式、活动、事故或案件等事件。"),
    _term("DefinedTerm", "概念、技术、行业、算法、术语、指标名称，以及“机器人、用户、记者”等泛称类别或类指词。"),
    _term("QuantitativeValue", "作为节点保存的数值、金额、比例、数量等量化值；日期、电话、编号不归入此类。"),
)


# 静态二元关系。方向是 Schema.org 属性的规范方向；原三元组方向相反时
# 由模型给出 rev=true，程序交换 subject/object。
STATIC_RELATIONS: tuple[Term, ...] = (
    _term("worksFor", "主体（通常是人）为某组织工作或任职；规范方向：任职者→组织。"),
    _term("memberOf", "主体是某组织、团体或联盟的成员；规范方向：成员→组织。"),
    _term("parentOrganization", "一个组织隶属于另一个更大的组织；规范方向：下级组织→上级组织。"),
    _term("owns", "主体拥有某个对象、公司、资产或子公司；规范方向：所有者→被拥有对象。"),
    _term("hasPart", "整体包含某个部分、组件或下属单元；规范方向：整体→部分。"),
    _term("location", "实体、设施或活动位于或发生于某地；规范方向：对象→地点。"),
    _term("knowsAbout", "人物或组织熟悉、关注或研究的领域、主题、技术；规范方向：人/组织→领域。"),
    _term("about", "作品、报告、信息或内容主要讨论某主题；规范方向：内容→主题。"),
    _term("mentions", "内容提到某个对象，但该对象不是主要内容；规范方向：内容→被提及对象。"),
    _term("creator", "作品、软件或技术成果的创作、开发者；规范方向：作品/成果→创作者。"),
    _term("publisher", "作品、报告或信息的出版、发布机构；规范方向：作品/信息→出版方。"),
    _term("manufacturer", "产品的生产制造方；规范方向：产品→制造商。"),
    _term("provider", "服务或供给物的提供、运营方；规范方向：服务/供给物→提供方。"),
    _term("isBasedOn", "作品、产品或方案基于某先前成果、技术或平台；规范方向：衍生对象→基础对象。"),
)


# Schema.org 现有 Action 类（以及通用上位类 Action）。动作节点用这些类，
# 不用本地自造动作类。原谓词保存在 Action.name 中。
ACTION_CLASSES: tuple[Term, ...] = (
    _term("Action", "通用动作上位类；仅当其他具体 Action 类都不合适时使用，原谓词写入 name。"),
    _term("CreateAction", "有意创造、生产、生成、建设出某结果的行动；发布、推出、研发、开发、生产、制造、建设、设立、成立、创办。"),
    _term("UseAction", "把某对象用于其预期用途；使用、应用、采用、搭载、部署、利用。"),
    _term("TradeAction", "商品、服务、资产或权益的经济交换；投资、融资、收购、出售、供应、采购、交易、回购。"),
    _term("InteractAction", "与另一人或组织互动；合作、对接、竞争、参与活动、出席、参展。"),
    _term("OrganizeAction", "组织、管理、主持、统筹或主办某活动/对象；主办、承办、组织、治理。"),
    _term("JoinAction", "加入某个组织、项目、计划或群体；加入、成为成员、参与组织。"),
    _term("CommunicateAction", "向他人传达信息或表达观点；表示、指出、介绍、回应、报道、披露、发布信息、采访。"),
    _term("ReplaceAction", "用新对象替代旧对象；替代、替换、取代。"),
    _term("UpdateAction", "改变、调整或升级对象的状态/性能；提升、降低、升级、改造、调整。"),
    _term("AssessAction", "形成看法、评价或比较；评价、对比、评估、领先、优于。"),
    _term("ControlAction", "控制、规范、监管或约束某对象；监管、规范、整治、治理、处罚。"),
)


ACTION_ROLES: tuple[Term, ...] = (
    _term("agent", "动作的直接执行者或驱动者。"),
    _term("participant", "共同参与者、合作方、交易对手或比较对象。"),
    _term("object", "动作作用的对象或受事者。"),
    _term("result", "动作产生、创建、发布或替换得到的新对象。"),
    _term("provider", "服务或供给物的提供者。"),
)


# 属性/限定项，不作为普通关系边。other 是属性类别的兜底，不另造本体类。
ATTRIBUTE_PROPERTIES: tuple[Term, ...] = (
    _term("alternateName", "简称、英文名、别名、又称、又名、全称等名称变体。"),
    _term("sameAs", "明确表示两个名称指称同一实体的不同标识。"),
    _term("startTime", "动作或事件开始的时间。"),
    _term("endTime", "动作或事件结束的时间。"),
    _term("datePublished", "作品、报告、信息正式发布或出版的日期。"),
    _term("PropertyValue", "规格、参数、数值、金额、比例或状态等属性值。"),
    _term("other", "其他属性或限定信息，无法归入以上 Schema.org 属性。"),
)

ENTITY_BY_NAME = {t.name: t for t in ENTITY_TYPES}
STATIC_BY_NAME = {t.name: t for t in STATIC_RELATIONS}
ACTION_BY_NAME = {t.name: t for t in ACTION_CLASSES}
ROLE_BY_NAME = {t.name: t for t in ACTION_ROLES}
ATTRIBUTE_BY_NAME = {t.name: t for t in ATTRIBUTE_PROPERTIES}


def _strip_prefix(raw: str) -> str:
    s = raw.strip().strip("`\"' ")
    for prefix in ("https://schema.org/", "http://schema.org/", "schema:"):
        if s.lower().startswith(prefix):
            return s[len(prefix) :]
    return s


def resolve_term(raw, table: dict[str, Term]) -> str | None:
    """把模型返回的类名规范到词表中的标准大小写；不认识返回 None。"""
    if not isinstance(raw, str) or not raw.strip():
        return None
    key = _strip_prefix(raw).lower()
    for name in table:
        if name.lower() == key:
            return name
    return None


def uri_for(name: str) -> str | None:
    for table in (ENTITY_BY_NAME, STATIC_BY_NAME, ACTION_BY_NAME, ROLE_BY_NAME, ATTRIBUTE_BY_NAME):
        if name in table:
            return table[name].uri
    return None
