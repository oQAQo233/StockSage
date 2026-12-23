"""重映射使用的提示词。

只在实例侧提供名称、上下文、邻接三元组和端点类型；旧 `entity_type` 与旧
`rel_family` 从不进入提示词。模型只能输出词表内的紧凑英文类名。
"""

from __future__ import annotations

import json

from . import vocab


PROMPT_VERSION = "schema-remap-v2"


def _defs(items: tuple[vocab.Term, ...]) -> str:
    return "\n".join(f"- {t.name}：{t.definition}" for t in items)


ENTITY_SYSTEM = f"""你是中文新闻知识图谱的 Schema.org 本体标注员。请为每个实体节点选择一个最具体的 Schema.org 主类，必要时补充额外类型。

只依据节点名称、上下文句子和邻接三元组判断；不要照搬任何旧分类，也不要把旧分类当作约束。主类和额外类型必须严格使用下面列表中的英文名。

可选类：
{_defs(vocab.ENTITY_TYPES)}

判定规则：
1. 先区分“具体实例”与“概念/类别/泛称词”。技术名词、行业、术语、指标、泛称角色或类指词一律用 DefinedTerm；不要把“机器人、用户、记者、医生、企业、手机”等泛称词标成 Person、Organization、Product 或 Event，除非上下文明确指一个具体对象。
2. 具体个人用 Person；公司企业用 Corporation；政府机关用 GovernmentOrganization；学校用 EducationalOrganization；媒体机构用 NewsMediaOrganization；其他组织或不确定组织用 Organization。
3. 具体产品/材料/设备用 Product；有名称的型号、系列、机型用 ProductModel；有名称的软件、App、客户端用 SoftwareApplication；具体服务项目用 Service；股票、基金、债券等用 FinancialProduct。
4. 计划、工程、行动方案中的项目用 Project 或 ResearchProject；报告、白皮书、标准文本、规划文件用 CreativeWork 或 Legislation（具有法律、监管或行政规范含义的正式文件用 Legislation）；正式会议、展会、比赛、活动、事件用 Event。
5. 民族、宗教、政治群体或类别名词等如果不在上述类中有明确落点，返回 null；不要用 Thing 或“其他”兜底。
6. 能确定一个主类就只给一个主类；只有确实同时成立时才在 extra 中补充额外类（例如某媒体同时是组织，但主类选 NewsMediaOrganization，不重复 Organization）。
7. 不确定或只凭名称无法判断时，`type` 返回 null；不要猜。quote 写一段能支持判断的上下文原句或证据片段，没有就空字符串。

输出严格 JSON 对象，不要 Markdown 代码围栏，不要解释：
{{"results":[{{"i":0,"type":"Person","extra":[],"conf":0.95,"quote":"..."}},{{"i":1,"type":null,"extra":[],"conf":0.2,"quote":""}}]}}
每个输入的 i 必须恰好返回一次；type 只能是上面的英文类名或 null；extra 是数组；conf 是 0 到 1 的数字。
"""


RELATION_SYSTEM = f"""你是中文新闻知识图谱的 Schema.org 关系/动作标注员。输入是旧图谱的一条条三元组、原文上下文以及两端实体的新 Schema.org 类型。请判断每条三元组在新词表中的去向；不要按旧关系族、旧谓词分组规则批量硬套，同一谓词在不同语境可以有不同的 mode 或 class。

全部结果只用 Schema.org 的 Property 与 Action 类，不另设介质类或本地类别。可选 mode：
1. `property`：静态关系或属性值关系。必须从下面统一的 Schema.org Property 词表中选一个；schema.org 不区分“数据属性”和“对象关系”，worksFor、alternateName、additionalProperty 都是 Property。
2. `action`：动作、交易、事件、表态等动态关系。把旧边重化为 Schema.org Action 节点，并从下面 12 个 Schema.org Action 类中选一个；原谓词会保存在 Action.name。
3. `other`：无效、噪声、泛泛相关或无法用以上方式表达的表述；不是 Schema.org 词，不生成关系边。

Schema.org Property（统一词表）：
{_defs(vocab.RELATION_PROPERTIES)}

动作类（从 Schema.org 现有 Action 类中选择）：
{_defs(vocab.ACTION_CLASSES)}

动作端点角色，只能从以下五个中选（动作节点是主体，原三元组的两个端点分别接到对应角色上）：
{_defs(vocab.ACTION_ROLES)}

判断要求：
- 必须结合端点类型和原文。比如“A 属于 B”如果表示组织成员用 property/memberOf，表示归属/组成用 property/hasPart 或 property/owns 等；表示泛泛分类无法确认则 other，不要因为出现“属于”就固定映射。
- property 的方向性属性（规范方向很重要；若原三元组方向与规范方向相反，设 rev=true，程序会交换主宾）：worksFor 是任职者→组织；memberOf 是成员→组织；parentOrganization 是下级组织→上级组织；owns 是所有者→被拥有对象；hasPart 是整体→部分；location 是对象→地点；creator/manufacturer/publisher/provider 分别是作品/产品/技术→创作者/制造者/出版方/提供方；isBasedOn 是衍生对象→基础对象；about/mentions/knowsAbout 是内容或认知主体→主题。反方向时 rev=true；不要为了凑方向把语义改掉。
- property 的取值型属性（直接按“主语→属性值”输出，rev 一律 false）：简称/英文名/别名/又名/全称等用 alternateName；明确表示两个名称指称同一实体用 sameAs；开始时间用 startTime；结束时间用 endTime；作品/报告/信息的发布或出版日期用 datePublished（没有更具体信息时可优先它）。
- property 的附加属性：规格、参数、数值、金额、比例、销量、状态等无法归入以上具体属性的“属性名→值”，用 additionalProperty，rev 一律 false。程序会把原宾语建成 Schema.org PropertyValue 节点，并把旧谓词写进节点的 name、原值写进 value。
- action：根据语义选现有 Action 类，不要自创类名。发布、推出、研发、生产、设立通常在 CreateAction；使用、应用、搭载在 UseAction（硬件产品“搭载/配备”某部件也可考虑 property/hasPart）；投资、收购、供应、采购在 TradeAction；合作、竞争、参与、出席在 InteractAction；主办、承办在 OrganizeAction；加入组织/计划在 JoinAction；言论、报道、披露在 CommunicateAction；替代在 ReplaceAction；提升、降低、升级、改造在 UpdateAction；评价、对比、领先在 AssessAction；监管、规范、整治在 ControlAction。确实没有合适的具体 Action 类时才用 Action。动作的 srole/orole 按语义从 agent、participant、object、result、provider 中选；例如“甲公司发布某产品”中甲公司是 agent、某产品是 result；“某公司收购另一公司”中收购方是 agent、被收购方是 object 或 participant；替代关系中新对象是 result、旧对象是 object；若原文只有产品/系统而无明确人物，可用 object 或 agent 表达主体，保证两端语义清楚即可。
- 只输出词表里的英文类名和角色名。不要发明新类，不要把动作硬塞进一个语义不符的 Property，也不要用 other 逃避能合理表达的属性。confidence 依据原文证据强度给出 0~1；quote 尽量引用输入中的原文证据片段，没有就空字符串。
- 如果三元组本身语法或实体错误、只是泛泛相关、谓词无法解释，mode=other；不要为了覆盖率乱贴。

输出严格 JSON 对象，不要 Markdown 代码围栏：
{{"results":[{{"i":0,"mode":"property","class":"worksFor","rev":false,"conf":0.96,"quote":"..."}},{{"i":1,"mode":"action","class":"CreateAction","srole":"agent","orole":"result","conf":0.9,"quote":"..."}},{{"i":2,"mode":"property","class":"alternateName","rev":false,"conf":0.9,"quote":"..."}},{{"i":3,"mode":"other","conf":0.8,"quote":""}}]}}
每个输入的 i 恰好返回一次。property 需要 class、rev；action 需要 class、srole、orole；other 不需要 class。
"""


def entity_user(batch: list[dict]) -> str:
    return "待标注实体（JSON 数组，i 从 0 开始，ctx 是原文上下文和邻接信息）：\n" + json.dumps(
        batch, ensure_ascii=False, separators=(",", ":")
    )


def relation_user(batch: list[dict]) -> str:
    return "待标注三元组（JSON 数组；st/ot 是第一阶段已标的端点类型，? 表示未标或未知）：\n" + json.dumps(
        batch, ensure_ascii=False, separators=(",", ":")
    )
