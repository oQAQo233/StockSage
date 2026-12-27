"""Offline, single-label proposals from raw mentions and local predicates."""
import re
from collections import defaultdict
from hashlib import sha256
from xml.etree import ElementTree

DBO = "http://dbpedia.org/ontology/"
OWL_SHA = "a0ca30c8f25cf2d2957639dcad4fd1115f37a856d6d542fd50bba3bf9fa6bf9f"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RDFS = "{http://www.w3.org/2000/01/rdf-schema#}"


class Ontology:
    def __init__(self, path):
        data = path.read_bytes()
        if sha256(data).hexdigest() != OWL_SHA:
            raise ValueError("Expected official dbpedia_2016-10.owl")
        self.terms = {}
        self.parents = defaultdict(set)
        self.constraints = defaultdict(list)
        for node in ElementTree.fromstring(data):
            kind = node.tag.split("}")[-1]
            uri = node.get(RDF + "about", "")
            if not uri.startswith(DBO) or kind not in ("Class", "ObjectProperty", "DatatypeProperty"):
                continue
            key = uri.removeprefix(DBO)
            self.terms[key, kind] = node.findtext(RDFS + "label[@{http://www.w3.org/XML/1998/namespace}lang='en']")
            for child in node:
                target = child.get(RDF + "resource", "")
                if child.tag in (RDFS + "subClassOf", RDFS + "subPropertyOf") and target.startswith(DBO):
                    self.parents[key].add(target.removeprefix(DBO))
                if child.tag in (RDFS + "domain", RDFS + "range"):
                    self.constraints[key].append((child.tag.removeprefix(RDFS), target))

    def isa(self, kind, parent):
        seen = set()
        todo = [kind]
        while todo:
            item = todo.pop()
            if item == parent:
                return True
            if item not in seen:
                seen.add(item)
                todo.extend(self.parents.get(item, ()))
        return False

    def allows(self, prop, left, right):
        if (prop, "ObjectProperty") not in self.terms:
            raise ValueError(prop)
        for side, uri in self.constraints[prop]:
            if uri.startswith(DBO) and not self.isa(left if side == "domain" else right, uri[len(DBO):]):
                return False
        return True


PLACES = {
    "Country": "中国 美国 法国 德国 日本 韩国 英国 俄罗斯 加拿大 印度 西班牙 意大利 巴西 澳大利亚 柬埔寨 马来西亚 印度尼西亚 老挝 越南 泰国 巴基斯坦 新加坡 瑞士 荷兰 墨西哥 瑞典 丹麦 阿联酋 新西兰 南非 埃及 菲律宾 缅甸 阿根廷 葡萄牙",
    "City": "北京 上海 天津 重庆 南京 杭州 成都 深圳 广州 武汉 南宁 长沙 苏州 西安 香港 青岛 大连 福州 郑州 宁波 东莞 合肥 昆明 济南 厦门 珠海 无锡 佛山 贵阳 哈尔滨 沈阳 南昌 拉萨 乌鲁木齐 太原 纽约 伦敦 巴黎 东京",
    "Province": "浙江 福建 江苏 广东 湖北 湖南 云南 贵州 安徽 山东 山西 陕西 四川 河北 河南 青海 江西 黑龙江 辽宁 甘肃 海南 吉林",
    "Continent": "亚洲 欧洲 非洲 大洋洲 北美洲 南美洲 南极洲",
}
KNOWN = {word: kind for kind, words in PLACES.items() for word in words.split()}
KNOWN.update(dict.fromkeys("Apple Huawei NVIDIA Tesla OpenAI 腾讯 百度 华为 阿里巴巴 京东 英特尔 苹果公司 比亚迪 美敦力 西门子医疗 波士顿科学 Anthropic vivo 小米 微软 谷歌 亚马逊 Meta 字节跳动 优必选 三星 高通 台积电 优理奇机器人".split(), "Company"))
KNOWN.update(dict.fromkeys("中新网 中新社 新华社 新浪科技 东盟 联合国 欧盟".split(), "Organisation"))
KNOWN.update(dict.fromkeys("AI 人工智能 机器学习 深度学习 具身智能 大模型 量子计算 5G 6G".split(), "ScientificConcept"))
KNOWN.update(dict.fromkeys("Google Microsoft AMD TCL 阿里巴巴 联想 西门子 安波福 智谱 科大讯飞 宁德时代 柯力传感 网宿科技 光峰科技 力量钻石 中国联通 中国电信 中国移动 中兴通讯 软通动力 金风科技 海尔智家".split(), "Company"))
KNOWN.update(dict.fromkeys("工信部 科技部 自然资源部 国家发展改革委 工业和信息化部 国家广播电视总局".split(), "GovernmentAgency"))
KNOWN.update(dict.fromkeys("微信 Siri 微信输入法 WorkBuddy 千问 豆包 Apple智能".split(), "Software"))
KNOWN.update({"大西洋": "Ocean", "太平洋": "Ocean", "连云港": "City", "乌镇": "Town"})

# Ordered suffixes. A generic class records a useful upper bound, not an exact match.
SUFFIX = [
    ("Bank", r"银行(股份有限公司)?"),
    ("Company", r".+(公司|集团|控股|有限公司|股份|Inc\.|Corp\.|Ltd\.)"),
    ("GovernmentAgency", r".+(管理局|管理部|政府|监管局|人民法院|检察院|大使馆|总领事馆|财政部|外交部|公安局|税务局|交通运输部|教育部|科技部|工信部|发改委|自然资源部)"),
    ("University", r".+大学"),
    ("School", r".+(中学|小学|学校|高中)"),
    ("EducationalInstitution", r".+学院"),
    ("Organisation", r".+(协会|学会|研究院|研究所|委员会|联合会|基金会|实验室|通讯社|联盟|商会|大学.+系|代表团|工作组|科研团队|课题组|分行|证券|事务所|报社)"),
    ("Hospital", r".+医院"), ("Museum", r".+博物馆"), ("Airport", r".+机场"),
    ("Province", r".+省"), ("City", r"(?!.*[城黑上股]市)[\u4e00-\u9fff]{2,6}市"),
    ("AdministrativeRegion", r".+(自治区|自治州|特别行政区|自治县|新区|县)"),
    ("Town", r".+镇"), ("Village", r".+村"),
    ("AcademicConference", r".+学术(会议|研讨会|年会|大会)"),
    ("Meeting", r".+(大会|论坛|会议|研讨会|峰会|报告会|座谈会|发布会|交流会|洽谈会)"),
    ("Event", r".+(博览会|展览会|进博会|展会|大赛|比赛|展览|活动|开幕式|闭幕式|仪式|庆典|嘉年华|交易会|路演|挑战赛|竞赛|赛事|颁奖典礼|音乐节|演习)"),
    ("Project", r".+(工程项目|项目)"), ("Award", r".+奖"),
    ("Automobile", r".*(汽车|轿车|客车|卡车|货车|跑车|SUV|轿跑|越野车|乘用车|重卡)"),
    ("Person", r"[\u4e00-\u9fff]某[\u4e00-\u9fff]?"),
    ("MobilePhone", r"(iPhone|一加 Ace|小米 \d|OPPO Find|vivo X|荣耀 \d)[a-zA-Z0-9 +.]*"),
    ("Device", r"(MacBook|iMac|iPad|Vision Pro|Apple Watch)[a-zA-Z0-9 +.]*"),
    ("Document", r".+(白皮书|报告|规划|行动方案|实施方案|意见|倡议书|备忘录|公告|通知|协议|条例|指南|政策文件|研究论文|蓝皮书)》?"),
    ("MobilePhone", r"(智能手机|折叠屏手机|iPhone\s?\d+( Pro)?( Max)?)"),
    ("Software", r".+(操作系统|应用程序|软件|客户端|浏览器|App|APP|小程序)"),
    ("Website", r".+(网站|官网)"),
    ("Device", r".*(机器人|无人机|芯片|传感器|处理器|计算机|电脑|摄像头|显示器|眼镜|电池|相机|服务器|处理器|手机|设备|仪器|望远镜|终端|充电桩|发动机|耳机|探测器|控制器|显示屏|路由器|打印机|激光器|加速器|电机|手表|存储器|转换器|治疗仪|检测仪|雷达)"),
    ("TopicalConcept", r".+(技术|算法|理论|产业|经济|行业|学科|领域|产业链|模式|策略|机制|理念|概念|趋势|方法|标准|工艺|架构|技术体系|技术路线)"),
]
BROAD = {"Organisation", "Place", "Event", "Device", "TopicalConcept", "Agent", "Work", "AdministrativeRegion"}
EMPLOYMENT = {"任职于", "就职于", "供职于", "工作于", "works_for"}
LOCATION = {"位于", "举办地", "举办地点", "坐落于", "所在地", "is_located_in", "located_in"}


def classify(name, sense, context, companies):
    if sense == "未决":
        return None, "ambiguous"
    if sense:
        if "公司" in sense:
            return "Company", "sense"
        if "政府" in sense or "行政主体" in sense:
            return "GovernmentAgency", "sense"
        if "活动" in sense:
            return "Event", "sense"
        if "行政区划" in sense:
            return "AdministrativeRegion", "sense"
        if "地理" in sense or "地点" in sense or "国家" in sense or "古镇" in sense:
            return KNOWN.get(name, "Place"), "sense"
        if "实物" in sense or "设备" in sense:
            return "Device", "sense"
        if "产业" in sense or "概念" in sense or "领域" in sense:
            return "TopicalConcept", "sense"
        return None, "sense_review"
    if name in KNOWN:
        return KNOWN[name], "lexicon"
    if name in companies:
        return "Company", "catalog_fullname"
    for kind, pattern in SUFFIX:
        if re.fullmatch(pattern, name):
            return kind, "suffix"
    subject, obj = context
    if "股票代码" in subject:
        return "Company", "stock_code"
    if subject & (EMPLOYMENT | {"担任董事长", "is_executive_of"}) or obj & {"创始人", "董事长", "首席执行官", "总经理", "负责人", "发言人"}:
        return "Person", "position"
    if obj & EMPLOYMENT:
        return "Organisation", "employment"
    if subject & {"举办地", "举办地点", "主办方"} or obj & {"出席", "参展", "主办", "承办"}:
        return "Event", "event_context"
    if obj & LOCATION:
        return "Place", "location_context"
    if name.startswith("《") and name.endswith("》"):
        return "Work", "title"
    return None, "unmapped"


# Actual relation direction, independent of the legacy predicate families.
RULES = [
    (EMPLOYMENT, "employer", False),
    (LOCATION, "location", False),
    ({"创始人", "创办人"}, "foundedBy", False),
    ({"创立", "创办"}, "foundedBy", True),
    ({"子公司"}, "subsidiary", False),
    ({"母公司"}, "parentCompany", False),
    ({"下设"}, "childOrganisation", False),
    ({"隶属于", "所属机构"}, "parentOrganisation", False),
    ({"包含", "包括", "includes", "组成部分包括"}, "isPartOf", True),
    ({"是组成部分", "是...的一部分", "is_part_of"}, "isPartOf", False),
    ({"使用", "采用", "利用", "搭载", "配备", "运用", "uses"}, "uses", False),
    ({"作者"}, "author", False),
    ({"撰写"}, "author", True),
    ({"出版"}, "publisher", True),
    ({"生产", "制造"}, "manufacturer", True),
    ({"开发", "研发", "联合研发"}, "developer", True),
    ({"基于"}, "basedOn", False),
    ({"参加", "出席", "参与", "参展"}, "roleInEvent", False),
    ({"出生于"}, "birthPlace", False),
    ({"运营"}, "operator", True),
    ({"首都"}, "capital", False),
    ({"总部位于"}, "headquarter", False),
    ({"所属行业"}, "industry", False),
    ({"简称", "又称", "别名", "又名", "英文名"}, "alias", False),
]
RELATIONS = {p: (kind, reverse) for labels, kind, reverse in RULES for p in labels}


def relation(ontology, predicate, subject, obj):
    if predicate not in RELATIONS:
        return None, False, "unmapped"
    prop, reverse = RELATIONS[predicate]
    left, right = (obj, subject) if reverse else (subject, obj)
    if prop == "alias":
        return prop, False, "literal"
    if prop == "developer" and not ontology.isa(left, "Work"):
        return None, False, "work_required"
    if not ontology.allows(prop, left, right):
        return None, False, "constraint_review"
    return prop, reverse, "mapped"
