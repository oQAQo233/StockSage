# Schema.org 系统介绍

> 整理日期：2026-12-23。内容分两部分：基础概念，以及 Action 与 Property 深入。
> 本项目把旧三元组重映射到 Schema.org 的具体程序，见同目录 [`schema_remap.md`](./schema_remap.md)。

---

## 一、Schema.org 是什么

### 一句话版本

Schema.org 是一套**公共词汇表**，用来在网页上标注「这页说的到底是什么东西」，让搜索引擎、AI、爬虫不用靠猜。

### 问题从哪来

网页本质上是给眼睛看的 HTML。你写 `<h1>苹果</h1>`，机器只知道「这是个很大的字」，它不知道这是水果、是公司，还是一个昵称。搜索引擎早期只能硬猜：看标题、看正文、看链接文字，猜错率很高。

2011 年，Google、微软 Bing、Yahoo!、Yandex 等几家搜索引擎公司联合发起了 Schema.org。道理很朴素：让每个网站自己发明一套词表，搜索引擎就得写一万个解析器；不如大家共用一本字典。现在它以 W3C 社区组（Schema.org Community Group）的形式开放维护，后来加入的 JSON-LD 成了 Google 官方推荐、也是事实上的首选写法。

### 关键：分清三样东西

一上来最容易绕晕的地方，是把下面这三层混为一谈。

**第一层，词汇表（vocabulary）。** 就是一本字典，规定「你允许用哪些名词、哪些属性」。名词叫 Type（类型），比如 `Book`、`Restaurant`、`Person`；属性叫 Property（属性），比如 `name`、`author`、`isbn`。这层不包括任何数据，只规定怎么表达。

**第二层，语法（encoding）。** 把这些词写进网页的具体格式，有三种：Microdata、RDFa、JSON-LD。现在事实上只用 JSON-LD，它是一段独立的 `<script>` 块，和排版代码分开放。

**第三层，实例数据（instance）。** 你这一页具体讲的那本书：《活着》、余华、某个 ISBN。这才是你真正动手写的东西。

打个比方：词汇表是菜单上的菜名和配料规定，语法是点菜的格式（写在纸条上还是扫码），实例是你今天真点的那一份宫保鸡丁。

### 词汇表长什么样

所有类型都从根类型 `Thing` 长出来，像一棵倒挂的树：

```
Thing
├── CreativeWork
│   ├── Article → NewsArticle / BlogPosting
│   ├── Book
│   ├── Movie
│   ├── HowTo → Recipe
│   └── Review
├── Event                    会议、演唱会、课程
├── Organization
│   └── LocalBusiness → Restaurant
├── Person
├── Place
├── Product
└── Intangible               抽象的东西：Rating、Offer、JobPosting、Language
```

子类型自动继承父类型的属性。`Book` 是 `CreativeWork` 的一种，所以它也能用 `name`、`url`、`image`，另外还有自己的 `author`、`isbn`、`numberOfPages`。

属性也有「期望值类型」（range）。`author` 期望是 `Person` 或 `Organization`，`datePublished` 期望是日期。填错了，验证工具会提醒你。

### 一个能跑的完整例子

假设有个餐厅页面，JSON-LD 长这样：

```html
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Restaurant",
  "name": "老张牛肉面",
  "image": "https://example.com/photo.jpg",
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "人民大街 100 号",
    "addressLocality": "长春",
    "addressRegion": "吉林",
    "postalCode": "130000",
    "addressCountry": "CN"
  },
  "telephone": "+86-431-1234567",
  "servesCuisine": "中餐",
  "priceRange": "¥¥",
  "openingHours": "Mo-Su 10:00-21:00"
}
</script>
```

逐行读：

- `@context` 是总开关，告诉解析器「下面这些词按 schema.org 解释」。**没有这一句，`name` 就只是个普通字符串，整段白写。**
- `@type` 声明这页说的是什么东西。一个页面可以放好几段，声明好几个类型。
- 后面的键值对就是属性。值可以是字符串、数字、日期，也可以嵌套另一个 `@type`（地址就是这么来的），还可以是数组。

### 三种写法

| 写法 | 长什么样 | 现状 |
|---|---|---|
| JSON-LD | 独立 `<script>` 块 | Google 首选，推荐用这个 |
| Microdata | 直接塞进 HTML 标签的 `itemprop` 属性 | 老站常见，和排版搅在一起 |
| RDFa | 类似 Microdata，更贴 RDF 规范 | 少见了，多见于出版、图书馆领域 |

三者语义等价，选 JSON-LD 就行。

### 标注了有什么用

**搜索引擎。** Google 的「富媒体搜索结果」：评分星星、价格区间、FAQ 折叠块、面包屑、招聘信息、食谱卡片、活动时间。这些都不是猜出来的，是你标出来喂进去的。

**其他读取方。** Bing、Yandex、Pinterest，Gmail 里的订单卡片和航班卡片，部分 AI 抽取工具，以及你自己写的爬虫。

**省事。** 同一套词，别人拿到你的数据不用再另写解析规则。

但必须说清一句：**标注了不等于一定展示。** 展示与否由搜索引擎自己决定，标注只是提供了可能性。而且标错（和页面可见内容对不上）可能被判成垃圾标注，比不标更糟。

### 几个常见误会

- 它不是 HTML 标准，也不是 W3C 的正式推荐标准，而是一套开放词汇表，不改变页面外观。
- 它不负责你「怎么存数据」，只负责「怎么在网页上声明数据」。数据库和 API 设计跟它无关。
- 词汇表很大（几百个类型、上千个属性），但没人全用。页面是什么，就标什么。
- 不是搜索引擎专属。你完全可以用它给自己的爬虫定数据契约。
- 和 Open Graph 的区别：OG 是给社交平台做分享卡片的，字段少、只能平铺；Schema.org 表达力强得多，支持嵌套和实体关系。两者可以共存。

### 和知识图谱的关系

常听到一句「RDF / OWL 是重本体，Schema.org 是轻本体」，大致准确。它有类型层级，有属性的定义域和值域，但没有 OWL 那套复杂推理公理。好处是好落地，代价是表达力有限，比如很难表达「所有书都必须有作者」这种约束。

所以很多知识图谱项目拿它当**对外发布用的词表**，内部再映射到自己更细的模型。新闻知识图谱也一样：抽出来的三元组谓词如果对齐到 schema.org 的属性，别人拿到就跑得通。

### 想动手的话

1. **Rich Results Test**（search.google.com/test/rich-results）：贴 URL 或代码，看能不能出富结果。
2. **Schema Markup Validator**（validator.schema.org）：只查语法和词汇对不对，不管搜索引擎支不支持。
3. **查词**：schema.org 全站可搜，每个类型页底下有 Properties 列表和「被哪些类型使用」。

一句话收尾：Schema.org 就是**给网页写注释的公共语法**——注释写对了，机器就不用猜。

---

## 二、Action：把「一件事」也当成一个对象

### 它在类型树里的位置

```
Thing
└── Action
    ├── ConsumeAction → ReadAction / WatchAction / ListenAction / EatAction
    ├── TradeAction   → BuyAction / SellAction / RentAction / PreOrderAction
    ├── TransferAction → GiveAction / LendAction / BorrowAction / PayAction
    ├── CommunicateAction → AskAction / CommentAction / ReplyAction / ShareAction
    ├── UpdateAction  → AddAction / DeleteAction / ReplaceAction
    ├── OrganizeAction → PlanAction → ReserveAction / ScheduleAction
    ├── MoveAction    → TravelAction / ArriveAction / DepartAction
    └── AssessAction  → ReviewAction / ChooseAction → VoteAction
```

`Action` 和 `Person`、`Place`、`Book` 平级，都是 `Thing` 的子类。它没有任何特殊机制，只是「名字是个动词」而已。

### 关键：有两种完全不同的用法

这两种用法最容易混淆，也决定你的标注到底有没有用。

#### 用法 A：描述一件已经发生、正在发生或将会发生的事

这时候把 Action 当成一个正常的实体来填字段：

```json
{
  "@context": "https://schema.org",
  "@type": "WatchAction",
  "agent": { "@type": "Person", "name": "张三" },
  "object": { "@type": "Movie", "name": "活着" },
  "startTime": "2026-12-20T20:00:00+08:00",
  "actionStatus": "https://schema.org/CompletedActionStatus"
}
```

这相当于「张三在 12 月 20 日晚上八点看了《活着》，看完了」。

#### 用法 B：描述这个对象身上还能做什么

这才是搜索引擎真正使用的那种，也是实际中最值得写的：

```json
{
  "@context": "https://schema.org",
  "@type": "WebSite",
  "url": "https://example.com/",
  "potentialAction": {
    "@type": "SearchAction",
    "target": {
      "@type": "EntryPoint",
      "urlTemplate": "https://example.com/search?q={search_term_string}"
    },
    "query-input": "required name=search_term_string"
  }
}
```

这段是站内搜索框（Google Sitelinks Searchbox）的经典写法。它在说：这个网站支持站内搜索，具体做法是把搜索词填进 `{search_term_string}` 这个位置。

`potentialAction` 本身是 `Thing` 的属性，所以**任何东西**都能挂它，值域是一个 `Action`。`EntryPoint` 是专门用来描述「怎么执行」的：

| 字段 | 说明 |
|---|---|
| `urlTemplate` | 带 `{占位符}` 的网址模板 |
| `actionPlatform` | 桌面网页、手机网页、HTTP API 接口、iOS 应用、安卓应用等 |
| `httpMethod` | GET、POST 这些 |
| `contentType` | 提交体的格式 |
| `encodingType` | 提交体的编码 |

### Action 的通用字段

不管是哪种用法，Action 上都有这么一组字段（以官网 `Action` 类型页为准）：

- `agent`：谁做的，动作的**直接执行者**，填 `Person` 或 `Organization`。
- `participant`：其他间接参与者（共同执行者）。
- `object`：动作对什么做的。
- `target`：作用目标，填 `EntryPoint` 或 URL。
- `result`：做完产生了什么。
- `instrument`：用什么工具做的。
- `startTime`、`endTime`：动作发生或持续的起止时间。
- `location`：在哪做的，可以是 `Place`、`PostalAddress`、`Text`，也可以是 `VirtualLocation`（线上活动就用这个）。
- `actionStatus`：`PotentialActionStatus`、`ActiveActionStatus`、`CompletedActionStatus`、`FailedActionStatus` 四选一。
- `error`：失败时的原因说明，失败动作可配合 `FailedActionStatus` 使用。

> **易混点：`agent` 和 `actor` 不是一回事。**
> Action 上的执行者字段是 `agent`，官网 Action 示例（如 `ListenAction`）一律用 `"agent"`。
> `actor` 是 `Movie`、`TVSeries`、`Episode`、`Event` 等类型上的「演员」属性，它取代的是旧的复数属性 `actors`，并不是 Action 的字段。别把影视的 `actor` 套到动作节点上。

### 三个要注意的地方

1. **搜索引擎真正支持的 Action 富结果很少，而且会调整。** 最经典的是站内搜索框（`SearchAction`），点餐、预订等场景也曾有支持。绝大多数 `XXXAction` 类型写了不会换来任何特殊展示，只对通用数据交换有用；具体支持以 Google 富结果测试和搜索中心文档为准。
2. **它不是事件日志。** 语法允许你记录，但没有任何机制保证你记、也没有任何人在核对。把业务审计塞进这里是不合适的。
3. **动词层级容易学错。** 比如「买」是 `TradeAction → BuyAction`，而「给」是 `TransferAction → GiveAction`。这两支语义不同：`TransferAction` 的核心是所有权或物品的转移。

---

## 三、Property：字段这一套怎么运作

### 一个属性页上的固定栏目

随便打开哪个属性（比如 `schema.org/author`），结构永远是这五块：

1. **定义**：一句人话。
2. **值类型（Values expected to be one of these types）**：允许填什么。
3. **可用在哪些类型（Used on these types）**：俗称「定义域」。比如 `author` 可用于 `CreativeWork` 和 `Rating`，值是 `Organization` 或 `Person`。
4. **子属性、父属性、反向属性**：属性本身也能分层（`rdfs:subPropertyOf`），在属性页的 Sub-properties / Super-properties 栏目列出；大量属性还成对互为反向（`owl:inverseOf`），例如 `parent`/`children`、`member`/`memberOf`、`isPartOf`/`hasPart`、`subEvent`/`superEvent`，以及 `owner`/`owns`、`subjectOf`/`about`、`mainEntityOfPage`/`mainEntity`。反向对写一边即可，两边都写时不要自相矛盾；Schema.org 不会自动推理补全另一边。
5. **例子**。

### 最重要的一点：它的约束是「提示」，不是「校验」

Schema.org 在 RDF 层用的是 `domainIncludes` 和 `rangeIncludes`，而不是 OWL 的 `domain` 和 `range`。这差别很实在：

- **一个属性可以挂在很多个类型上。** `name` 挂在 `Thing` 上，于是天下万物都能用；`author` 则同时可用于 `CreativeWork`、`Rating` 等。
- **一个属性可以有多个合法值类型。** `startDate` 同时接受 `Date`、`DateTime`、`Time`。
- **没有「必填」这个概念。** 你不能用 Schema.org 说「Book 必须有 author」。它只描述「可以怎么说」，不描述「必须怎么写」。

所以标注时写错了类型，Schema.org 自己不会报错，只有 `validator.schema.org` 会提醒。真想加约束，得另写 JSON Schema、SHACL 或自己的校验规则——**词汇表和校验器是两件事**。

### 值有五种形态

| 形态 | 例子 | 注意 |
|---|---|---|
| 字面量 | `"name": "老张牛肉面"` | 以纯文本为主，HTML 常被消费方剥掉 |
| 实体引用 | `"author": {"@type": "Person", "name": "余华"}` | 可以只写名字，也可以写一整套 |
| 枚举值 | `"availability": "https://schema.org/InStock"` | 也可写 `{"@type": "InStock"}` |
| 结构化值 | `PostalAddress`、`GeoCoordinates`、`QuantitativeValue`、`MonetaryAmount`、`Rating`、`Offer`、`ContactPoint`、`OpeningHoursSpecification` | 这类不是「实体」，是几个字段捆一起的小盒子 |
| 数组 | `"author": [ {...}, {...} ]` | 多值一律用数组 |

### 最该记住的坑：日期、时长和单位

- `Date` 写 `2026-12-23`。
- `DateTime` 写 `2026-12-23T22:45:30+08:00`。**不带时区就是含糊的**，消费方没法判断这是北京时间还是 UTC。
- `Time` 写 `22:45:30`。
- `Duration` 用 ISO 8601 时长格式：`PT1H30M` 是一小时半，`P1D` 是一天，而不是「90 分钟」这种人话。
- 带单位的数值用 `QuantitativeValue`：`value` 加 `unitCode`（UN/CEFACT 代码，如 `KGM` 表示千克、`CMT` 表示厘米），或者用 `unitText` 写人话 `"cm"`；区间用 `minValue`、`maxValue`。
- 钱用 `MonetaryAmount`：`value` 加 `currency`（ISO 4217 三字母代码，如 `CNY`）。

### 三个特别容易混的属性

这三个几乎每个标注过的人都要踩一次：

- `url`：这个东西**自己的主页**。
- `identifier`：这个东西**在某个系统里的编号**，ISBN、DOI、SKU、学号都算；它可以是文本、URL，或一个 `PropertyValue`。
- `sameAs`：指向**别处**同一个实体的权威页面（Wikipedia、Wikidata、官网）。官网定义是「一个无歧义表明该条目身份的参考网页 URL」。

`mainEntityOfPage` 要单独记：它说的是「这一页主要讲的是这个东西」，主语是页面，不是东西本身；它和 `mainEntity` 互为反向属性。

### 扩展用的补充属性：`additionalProperty` + `PropertyValue`

词汇表里找不到合适的字段时，不要自造属性。官方提供的扩展口子是：

```json
"additionalProperty": {
  "@type": "PropertyValue",
  "name": "辣度",
  "value": 3,
  "propertyID": "https://example.com/props/spiciness"
}
```

`propertyID` 给一个 URI，别人拿到就能对上你的定义。这是长期可维护的做法，比满篇自造的 `xxx_rel` 强得多。注意 `PropertyValue` 是一个 Class（类型），不是 Property；真正的属性是 `additionalProperty`。

### 它不能做什么

列清楚比较好，因为很多人对它期望过高：

- 不能表达**必填**、**唯一**、**取值范围**。
- 不能做**推理**（比如你标了 `memberOf`，不会自动推出对方的 `member` 里有你）。
- 不能表达**条件依赖**（「有 ISBN 就必须有出版社」这种写不出来）。
- 不校验你写的值跟页面可见内容是否一致；但那不代表可以乱写，搜索引擎会自己比对，对不上就算垃圾标注。

---

## 四、两个合起来看

整套东西只有一条规则，说穿很简单：

> **类型挂属性，属性挂值，值还可以是另一个类型。**

Action 一点都不例外：它的 `agent`、`object`、`result`、`participant` 全是属性，`potentialAction` 也是 `Thing` 上的一个属性。它唯一的特殊之处是名字是动词、描述的是一件事。

---

## 五、给做知识图谱的人三句实在话

1. **抽三元组时，谓词优先对齐已有的 Schema.org 属性。** `author`、`datePublished`、`location`、`memberOf`、`sameAs` 这些现成的先用；对不上的再走 `additionalProperty` + `PropertyValue`，别一上来就自造谓词。这样别人拿到你的数据零学习成本。
2. **实体消解最硬的判据是 `sameAs`。** 两边都指向同一个 Wikidata 或 Wikipedia URL，那基本就是同一个东西，比名字字符串相似度可靠得多。
3. **给每个实体一个稳定的 `@id`。** 同一个 `@id` 出现两次就是同一个实体，这是 JSON-LD 的合并语义。别用数组下标或自增 ID，换个页面就全错。

> 本项目里如何把旧节点、旧三元组重映射到这套词表（21 个类、20 个 Property、12 个 Action 类，以及 `agent` / `participant` / `object` / `result` / `provider` 这些动作角色属性），见 [`schema_remap.md`](./schema_remap.md)。
