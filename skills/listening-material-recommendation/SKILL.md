# 听力材料分析与推荐

## 唯一入口

仅当学习者用自然语言请求“推荐一个适合我听力的播客/有声书/视频”（或同义表达）时调用本能力。推荐不等于练习完成，也不启动初测。

实现入口是 `listening_recommendation.recommend_materials(request, inventory=..., learner_evidence=...)`。`inventory` 由调用方提供，优先使用其中已有、免费的入口；本能力不联网补齐库存。

## 输出契约

返回四类小清单：

- `podcasts`：2 个主选，最多 3 个备选；不足不凑数。
- `audiobooks`：1 个主选，最多 2 个备选；不足不凑数。
- `videos`：1 个主选，最多 2 个备选；不足不凑数。
- `echo_candidates`：1 个主选，最多 2 个备选；只是片段推荐，不制作材料。

每项必须给出标题、具体单集或章节、收听入口、时长、文本/字幕可用性、分析范围、用途和理由。无法核实的值写 `未知`。

## 证据边界

- 有 `audio_sample` 时，分析范围只覆盖给定秒数，并可观察语速、连读/弱读、口音、人数和噪声。
- 没有音频样本时，`analysis.status` 为 `initial_estimate`，依据是文本/简介或库存字段；不得声称听过原声。
- 阅读难度与听力难度分别放在 `evidence.reading_difficulty` 和 `evidence.listening_difficulty`；“同一故事阅读轻松、盲听吃力”不升级等级，`level_changed` 保持 `false`。
- 可用同一 `story_id` 关联书、音频和视频，但关联不是新的实测证据。

## 副作用边界

此能力是纯推荐：不调用 `echo_method`，不下载、收录、登录、购买、订阅或写入学习记录。返回值中的 `side_effects` 固定将这些动作标为 `false`。
