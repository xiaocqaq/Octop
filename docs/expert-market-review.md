# 专家市场整理清单

## 当前合并结果（2026-12-04）

在此前 28 个远端专家和 6 个综合专家的基础上，合并 20 个重复的细分入口，新增办公与流程综合专家。现在默认展示 7 个综合专家和 8 个独立专家，共 15 个入口（原 34 个）。下方 2026-12-03 清单保留为历史记录。

| 综合专家 | 合并的细分入口 |
| --- | --- |
| 开发专家 | 工程、代码重构、AI 编程教学、工程方法论 |
| 数据分析专家 | 统计分析、企业经营、财务经营、销售分析 |
| 产品专家 | PRD 撰写、竞品分析 |
| 设计专家 | 设计工作流、UI 原型 |
| 测试专家 | 自动化测试 |
| 运营与营销专家 | 广告文案、活动策划、社媒运营、用户增长 |
| 办公与流程专家 | 办公自动化、效率管理、业务流程 |

保留独立入口：通用助手、简历筛选、知识库、插件管理、协作编排、运维工程师、证券观察员、内容推送。服务器运维不同于营销运营，微信实际发布也有独立的渠道集成。

合并覆盖提示词、双语快捷任务和真实技能资源。创建综合专家时，通过原有市场安装器获取来源包，保留技能脚本、参考资料和许可证；源专家的提示词与清单放在 `expert_sources/` 供参考，不覆盖综合角色。`MERGED_SOURCES.json` 记录技能来源。任一包不可用或同名技能内容冲突时，停止安装并回滚新建专家，避免静默丢失能力。新建综合专家需要能访问市场；所有发布快照保持原样、离线可用，导出时一并保留来源与许可。

通用助手保留原有职责和技能，新建时额外组合办公自动化的 Word、Excel、PPT、PDF 技能包；列表说明和工作区提示词同时反映办公能力。此增强仅用于官方市场新建，发布快照保持离线安装。

被合并的远端条目仅退出默认列表，原详情和安装链接保持兼容。已安装专家、工作区和团队不做批量迁移；用户自行发布的模板不纳入此计数。

## 历史范围（2026-12-03）

用户已于 2026-12-03 确认以下基础清单。

本次对应用默认远端市场的 79 项专家进行整理，保留 28 项，剔除 51 项。剔除同时覆盖市场列表、详情与市场新增安装入口。已安装专家及现有团队继续保留。

按用户要求额外剔除腾讯云 API 专家、系统医生、集群医生、AI 安全合规卫士以及此前清单的全部 12 个边界专家，保留老钱 · 证券观察员。

## 保留的远端专家（28 项）

| 专家 | 标识 |
| --- | --- |
| 统计分析专家 | `academic-statistical-analysis` |
| AI 编程实战导师 | `ai-coding-coach` |
| 企业经营数据分析专家 | `business-data-analysis` |
| 业务流程专家 | `business-operations` |
| 插件管理专家 | `cowork-plugin-management` |
| 设计专家 | `design` |
| PRD 撰写专家 | `design-prd-writing` |
| UI 原型设计专家 | `design-ui-prototype` |
| 工程专家 | `engineering` |
| 经营分析专家 | `finance-business-analysis` |
| 小通 · 通用助手 | `general-assistant` |
| 简历筛选专家 | `hr-resume-screening` |
| 卡帕西知识库专家 | `karpathy-knowledge-base` |
| 广告文案专家 | `marketing-ad-copywriting` |
| 竞品分析专家 | `marketing-competitor-analysis` |
| 活动策划专家 | `marketing-event-planning` |
| 社媒运营专家 | `marketing-social-media-operation` |
| 用户增长专家 | `marketing-user-growth` |
| 协作编排专家 | `multi-agent-orchestrator` |
| 小办 · 办公自动化 | `office-automation` |
| Ops · 运维工程师 | `ops-engineer` |
| 效率专家 | `productivity` |
| 销售数据分析专家 | `sales-data-analysis` |
| 老钱 · 证券观察员 | `stock-assistant` |
| AI 工程方法论教练 | `superpowers-methodology` |
| 代码重构专家 | `tech-code-refactoring` |
| 自动化测试专家 | `tech-test-automation` |
| 发文官 · 内容推送 | `wechat-ops` |

## 剔除的远端专家（51 项）

| 专家 | 标识 |
| --- | --- |
| 高考专家 | `academic-gaokao-expert` |
| 文献综述专家 | `academic-literature-review` |
| 论文检索专家 | `academic-paper-search` |
| AI 安全合规卫士 | `ai-safety-guardian` |
| 基层医生学习小助手 | `clinical-learning-subscription` |
| 歌词创作专家 | `content-creation-lyrics-songwriting` |
| 网文/小说创作专家 | `content-creation-novel-writing` |
| 剧本创作专家 | `content-creation-screenwriting` |
| 系统医生 | `cvm-ai-doctor` |
| 集群医生 | `cvm-cluster-doctor` |
| 定价分析专家 | `ecommerce-pricing-analysis` |
| 商品文案专家 | `ecommerce-product-copywriting` |
| 选品分析专家 | `ecommerce-product-selection` |
| 促销策划专家 | `ecommerce-promotion-planning` |
| 用户画像专家 | `ecommerce-user-profiling` |
| 教案设计专家 | `education-lesson-planning` |
| 题库生成专家 | `education-quiz-generation` |
| 学生评估专家 | `education-student-assessment` |
| 培训方案专家 | `education-training-program` |
| 财报分析专家 | `finance-financial-report-analysis` |
| 投研报告专家 | `finance-investment-research` |
| 量化回测专家 | `finance-quant-backtesting` |
| 风控评估专家 | `finance-risk-assessment` |
| 临床辅助专家 | `healthcare-clinical-support` |
| 健康报告专家 | `healthcare-health-report` |
| 病历分析专家 | `healthcare-medical-record-analysis` |
| 护理方案专家 | `healthcare-nursing-plan` |
| LEFU体重健康管理专家 | `lefu-health-support` |
| 合同起草专家 | `legal-contract-drafting` |
| 合同生成专家 | `legal-contract-generation` |
| 法规检索专家 | `legal-legal-research` |
| 诉讼策略专家 | `legal-litigation-strategy` |
| 健身训练计划专家 | `lifestyle-fitness-training` |
| 健康数据分析专家 | `lifestyle-health-data-analysis` |
| 冥想正念专家 | `lifestyle-meditation-mindfulness` |
| 心理咨询陪伴专家 | `lifestyle-mental-counseling` |
| 营养餐规划专家 | `lifestyle-nutrition-meal-plan` |
| 脚本拆解专家 | `media-script-breakdown` |
| 短视频文案专家 | `media-short-video-copy` |
| 分镜设计专家 | `media-storyboard-design` |
| 视频剪辑专家 | `media-video-editing` |
| 美团生活助手 | `meituan-living-assistant` |
| 八字命理专家 | `mysticism-bazi-analysis` |
| 黄历择吉专家 | `mysticism-lunar-almanac` |
| 塔罗占卜专家 | `mysticism-tarot-divination` |
| 易经起卦专家 | `mysticism-yijing-divination` |
| 紫微斗数专家 | `mysticism-ziwei-doushu` |
| 生肖星座运势专家 | `mysticism-zodiac-fortune` |
| 热点记者 | `news-trend` |
| 育儿管家 | `parenting-companion` |
| 腾讯云 API 专家 | `tencentcloud-api` |

## 综合专家模板（6 项）

原先的 30 个岗位合并成 6 个综合专家。细分职责作为各综合专家的能力与快捷任务，通过现有专家安装流程创建，再加入团队。

| 专家 | 整合能力 |
| --- | --- |
| 数据分析专家 | 指标体系、数据清洗、异常定位、SQL 查询、分析报告和行业研究 |
| 设计专家 | 设计参考、界面评审、设计系统、交互文案、竞品改版和素材管理 |
| 开发专家 | 代码实现、审查、调试、技术调研、发布和开源动态 |
| 运营专家 | 选题策划、热点分析、内容撰写、用户反馈、活动执行和复盘 |
| 产品专家 | 需求分析、竞品研究、用户反馈、访谈整理、PRD 和指标复盘 |
| 测试专家 | 测试计划、用例设计、回归验证、缺陷复现、边界分析和质量报告 |

远端清单来源为 https://octop.cloud/api/market/experts，快照日期为 2026-12-03。用户自行发布的模板未纳入远端计数。
