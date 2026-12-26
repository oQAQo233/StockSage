# Schema.org 重映射报告

- 生成时间：2026-12-23T08:17:20+00:00
- 模型：`iceman-contributor-free`
- 输入库：`C:\JRTAT\Application\DSH\workspace\knowlegde_merge\out\kg.sqlite3`

## 实体类（Schema.org）

- 已处理节点：10760；有类型：10697；保持未标注：63
- 出现的 Schema.org 主类：21 种；带额外类型节点：119

| 主类型 | 节点数 |
|---|---:|
| `DefinedTerm` | 3744 |
| `Person` | 1052 |
| `Product` | 880 |
| `Organization` | 724 |
| `SoftwareApplication` | 681 |
| `Corporation` | 674 |
| `ProductModel` | 453 |
| `AdministrativeArea` | 431 |
| `Event` | 349 |
| `GovernmentOrganization` | 294 |
| `CreativeWork` | 251 |
| `CivicStructure` | 236 |
| `Place` | 235 |
| `Service` | 169 |
| `Project` | 164 |
| `EducationalOrganization` | 161 |
| `NewsMediaOrganization` | 91 |
| `Legislation` | 41 |
| `QuantitativeValue` | 39 |
| `ResearchProject` | 15 |
| `FinancialProduct` | 13 |

## 关系/动作（Schema.org）

| 处置 | 条数 |
|---|---:|
| property | 4837 |
| action | 6455 |
| other | 2054 |

- Schema.org Property：20 种；Action 类：12 种。other 是未映射/无效三元组的内部记录，不生成边。
- 派生：Action 节点 6455 个；PropertyValue 节点 74 个；关系边 17895 条（property 4763 + action_role 12910 + property_value 74 + property_value_field 148）。

### Schema.org Property 分布

| Property | IRI | 处置条数 |
|---|---|---:|
| `hasPart` | https://schema.org/hasPart | 1181 |
| `worksFor` | https://schema.org/worksFor | 998 |
| `location` | https://schema.org/location | 987 |
| `about` | https://schema.org/about | 362 |
| `alternateName` | https://schema.org/alternateName | 278 |
| `knowsAbout` | https://schema.org/knowsAbout | 217 |
| `isBasedOn` | https://schema.org/isBasedOn | 171 |
| `memberOf` | https://schema.org/memberOf | 122 |
| `parentOrganization` | https://schema.org/parentOrganization | 109 |
| `owns` | https://schema.org/owns | 104 |
| `additionalProperty` | https://schema.org/additionalProperty | 74 |
| `provider` | https://schema.org/provider | 58 |
| `creator` | https://schema.org/creator | 50 |
| `manufacturer` | https://schema.org/manufacturer | 48 |
| `mentions` | https://schema.org/mentions | 29 |
| `publisher` | https://schema.org/publisher | 22 |
| `sameAs` | https://schema.org/sameAs | 14 |
| `startTime` | https://schema.org/startTime | 7 |
| `datePublished` | https://schema.org/datePublished | 5 |
| `endTime` | https://schema.org/endTime | 1 |

### 动作类分布

| Action 类 | IRI | 条数 |
|---|---|---:|
| `CreateAction` | https://schema.org/CreateAction | 1369 |
| `UseAction` | https://schema.org/UseAction | 973 |
| `CommunicateAction` | https://schema.org/CommunicateAction | 895 |
| `InteractAction` | https://schema.org/InteractAction | 857 |
| `Action` | https://schema.org/Action | 729 |
| `UpdateAction` | https://schema.org/UpdateAction | 427 |
| `OrganizeAction` | https://schema.org/OrganizeAction | 371 |
| `AssessAction` | https://schema.org/AssessAction | 300 |
| `TradeAction` | https://schema.org/TradeAction | 293 |
| `ControlAction` | https://schema.org/ControlAction | 139 |
| `JoinAction` | https://schema.org/JoinAction | 66 |
| `ReplaceAction` | https://schema.org/ReplaceAction | 36 |

## LLM 调用

- 缓存 590 条；调用记录 592 次；状态 {'error': 1, 'invalid': 1, 'ok': 590}；记录成本合计 0.0（免费模型应为 0）。

## 文件

- `C:\JRTAT\Application\DSH\workspace\knowlegde_merge\out\schema_remap\entity_remap.csv`
- `C:\JRTAT\Application\DSH\workspace\knowlegde_merge\out\schema_remap\triple_remap.csv`
- `C:\JRTAT\Application\DSH\workspace\knowlegde_merge\out\schema_remap\action_nodes.csv`
- `C:\JRTAT\Application\DSH\workspace\knowlegde_merge\out\schema_remap\property_value_nodes.csv`
- `C:\JRTAT\Application\DSH\workspace\knowlegde_merge\out\schema_remap\relation_edges.csv`
