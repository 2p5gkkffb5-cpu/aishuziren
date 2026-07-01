# AI数字人直播MVP技术Spec：3060本地小型版（美食团购券）

版本：v0.1  
日期：2026-07-01  
目标：先在现有电脑上跑通一个可演示、可迭代的本地小型数字人直播系统，用于美食团购券讲解、商品切换、基础问答和OBS推流。

---

## 1. 结论

你现在这台电脑：

- GPU：RTX 3060
- CPU：Ryzen 5 5600
- 内存：16GB
- 硬盘：1TB SSD

可以先跑一个“小型本地MVP”，但不建议一开始就做“全本地、全实时、商用稳定”的完整系统。

最现实的第一版是：

```text
团购券数据 -> 话术生成 -> TTS音频 -> 数字人视频片段 -> 播放队列 -> OBS -> 抖音直播伴侣
```

第一版重点不是追求完全实时生成，而是先把直播链路跑通：

- 能导入团购券。
- 能自动生成讲解话术。
- 能生成或播放数字人口播片段。
- 能在A商品讲完当前句后平滑切到B商品。
- 能让运营人员手动接管、切商品、插播回答。
- 能接入OBS，后续再推到抖音直播伴侣。

---

## 2. MVP边界

### 2.1 第一版要做

1. 商品库
   - 使用 CSV 或 SQLite 管理美食团购券。
   - 每个商品包含套餐内容、价格、门店、商圈、使用规则、退款规则、预约规则、亮点和FAQ。

2. 话术生成
   - 根据商品字段生成开场、卖点、规则说明、催单、常见问题回答。
   - 第一版可以先用模板，后续接大模型API或本地小模型。

3. TTS生成
   - 将话术生成音频。
   - 第一版优先用云TTS或轻量本地TTS，保证速度和稳定性。

4. 数字人片段生成
   - 输入：音频 + 数字人形象。
   - 输出：可被OBS播放的视频片段。
   - 第一版可以先离线生成或准实时生成，不强行要求毫秒级实时。

5. 播放队列
   - 每个商品生成多个“句子级片段”。
   - 当前商品播放时，提前预热下一个商品。
   - 切换商品时等当前句结束，立即播放新商品队列。

6. OBS输出
   - 第一版通过本地文件夹或浏览器源输出。
   - OBS负责画面合成、素材叠加和推流。

7. 运营控制台
   - 第一版可以是命令行或简单网页。
   - 支持选择商品、切换商品、插播话术、暂停、继续、人工接管。

### 2.2 第一版不要做

以下内容先不做，否则3060机器会很容易卡死或项目复杂度失控：

- 不做全自动无人直播闭环。
- 不做自动下单、绕平台接口、绕过直播平台规则。
- 不做复杂肢体动作、全身3D、动捕。
- 不做全本地大模型 + 本地TTS + 本地数字人三者同时高并发实时推理。
- 不做抖音弹幕全自动接管，第一版先用人工输入模拟。
- 不做完整CRM、订单系统、商家系统。

---

## 3. 业务场景

你的业务是美食团购券，不是实物电商。

因此数字人不需要复杂的“拿起商品、展示包装、换角度”等动作。更重要的是：

- 套餐讲清楚。
- 价格讲清楚。
- 门店位置讲清楚。
- 使用规则讲清楚。
- 预约、节假日、退款规则讲清楚。
- 用图片、短视频、信息卡片展示菜品和门店。
- 主播负责口播、引导、答疑、制造下单理由。

推荐画面结构：

```text
左侧/中间：数字人半身主播
右侧：团购券信息卡片
底部：价格、门店、有效期、预约规则
背景：门店图、菜品图、短视频素材轮播
```

这比“全身数字人复杂动作”更适合团购券直播，也更适合3060本地MVP。

---

## 4. 总体架构

```mermaid
flowchart LR
  A["团购券数据 CSV/SQLite"] --> B["内容服务 content_service"]
  B --> C["TTS服务 tts_service"]
  C --> D["数字人服务 avatar_service"]
  D --> E["片段缓存 output/video"]
  E --> F["播放队列 playlist_service"]
  F --> G["OBS输出 obs_bridge"]
  G --> H["抖音直播伴侣"]

  I["运营控制台 operator_console"] --> B
  I --> F
  J["弹幕/问题输入 后续接入"] --> B
```

### 4.1 服务拆分

| 模块 | 职责 | 第一版建议 |
|---|---|---|
| product_store | 管理团购券数据 | CSV优先，后续SQLite |
| content_service | 生成话术、FAQ回答 | 模板优先，后续LLM |
| tts_service | 文本转语音 | 云TTS或轻量本地 |
| avatar_service | 音频转数字人视频 | Wav2Lip/LivePortrait/MuseTalk轻量方案 |
| playlist_service | 播放队列、预热、切商品 | 必做 |
| obs_bridge | 输出给OBS | 文件夹/浏览器源优先 |
| operator_console | 人工控制 | CLI优先，后续Web |

---

## 5. 技术选型

### 5.1 最小可跑版本

| 层级 | 技术 | 原因 |
|---|---|---|
| 主语言 | Python | AI模型、音视频处理生态完整 |
| Web API | FastAPI | 后续方便做控制台 |
| 数据 | CSV + SQLite | 第一版足够，不引入复杂数据库 |
| 音视频处理 | FFmpeg | 合成、转码、切片必备 |
| 直播推流 | OBS Studio | 稳定、通用、可对接抖音直播伴侣 |
| 大模型 | 先模板，后API/本地7B量化 | 3060不适合一上来跑大模型高并发 |
| TTS | 云TTS/轻量本地TTS | 第一版优先稳定 |
| 数字人 | Wav2Lip/LivePortrait/MuseTalk方向 | 先做半身口播，不做复杂动作 |
| 控制台 | CLI -> Web | 先跑通，再优化体验 |

### 5.2 后续升级版本

| 能力 | 可升级方案 |
|---|---|
| 本地LLM | Qwen 7B/14B量化、Ollama、llama.cpp |
| 推理服务 | vLLM，但更适合更大显存机器 |
| TTS | CosyVoice/FunAudioLLM方向 |
| 数字人实时 | MuseTalk、LivePortrait、定制推理服务 |
| 队列 | Redis |
| 控制台 | Next.js/Vue + FastAPI |
| OBS控制 | obs-websocket |
| 商品知识库 | SQLite + 向量库，或先不用向量库 |

---

## 6. 本机硬件评估

### 6.1 当前机器能做什么

| 能力 | 当前3060机器可行性 |
|---|---|
| OBS推流 | 可行 |
| 播放预生成视频 | 可行 |
| 生成TTS音频 | 可行 |
| 小模型话术生成 | 勉强可行，建议先API或模板 |
| 数字人口型离线生成 | 可行，但速度取决于模型 |
| 数字人准实时生成 | 有机会，但要降分辨率、降帧率 |
| 商用级全实时直播 | 不建议 |

### 6.2 建议升级

最低建议：

- 内存从16GB升级到32GB。

如果要接近商用全实时：

- RTX 4090 起步。
- 更稳的方案是双GPU：一张跑数字人，一张跑LLM/TTS/视频处理。
- CPU、内存、散热、电源也要同步升级。

---

## 7. 数据结构

第一版用 `data/deals.csv`。

字段建议：

| 字段 | 说明 |
|---|---|
| deal_id | 团购券ID |
| merchant_name | 商家名称 |
| title | 套餐标题 |
| price | 直播价/团购价 |
| original_price | 原价 |
| package_items | 套餐内容 |
| address | 门店地址 |
| business_area | 商圈 |
| valid_time | 有效期 |
| reservation_required | 是否需要预约 |
| holiday_policy | 节假日是否可用 |
| refund_policy | 退款规则 |
| parking | 停车信息 |
| phone | 门店电话 |
| highlights | 卖点 |
| forbidden_terms | 禁止话术，例如不能说“全网最低” |
| faq_json | 常见问题 |
| image_paths | 菜品/门店图片 |
| video_paths | 菜品/门店短视频 |

示例：

```csv
deal_id,merchant_name,title,price,original_price,package_items,address,business_area,valid_time,reservation_required,holiday_policy,refund_policy,parking,phone,highlights,forbidden_terms,faq_json,image_paths,video_paths
D001,某某烤肉,双人烤肉套餐,99,168,"五花肉/牛肋条/饮品/小菜","XX路88号","万达商圈","购买后30天内有效","需要提前2小时预约","节假日通用，以门店实际为准","未使用可退","商场停车场","13800000000","适合约会/朋友聚餐/分量足","全网最低;保证最好","[{""q"":""周末能用吗"",""a"":""以券面规则为准，当前套餐标注节假日通用。""}]","assets/deals/D001/1.jpg","assets/deals/D001/1.mp4"
```

---

## 8. 商品切换不卡顿的设计

核心原则：

```text
切换时不临时生成，只切播放队列。
```

### 8.1 队列模型

```text
active_product      当前正在讲的商品
active_queue        当前商品的句子级视频片段队列
preload_product     即将切换的商品
preload_queue       已预生成好的下一个商品队列
```

### 8.2 切换流程

```mermaid
sequenceDiagram
  participant Op as 运营
  participant PL as playlist_service
  participant CS as content_service
  participant TTS as tts_service
  participant AV as avatar_service
  participant OBS as OBS

  Op->>PL: 选择商品B
  PL->>CS: 生成商品B话术
  CS->>TTS: 生成商品B音频
  TTS->>AV: 生成商品B视频片段
  AV->>PL: 写入preload_queue
  PL->>OBS: 商品A当前句继续播放
  PL->>OBS: A当前句结束
  PL->>OBS: 切换商品B片段和信息卡片
```

### 8.3 为什么能不卡

不卡顿不是因为模型特别快，而是因为系统提前准备：

- 商品B的话术提前生成。
- 商品B的音频提前生成。
- 商品B的视频片段提前生成。
- 商品B的信息卡片提前加载。
- 当前商品A只播完当前句，不等整段结束。
- 切换动作只发生在句子边界。

### 8.4 句子级片段

不要把一个商品生成成5分钟长视频。

应该拆成多个短片段：

```text
01_opening.mp4       8-12秒
02_package.mp4       10-20秒
03_price.mp4         8-12秒
04_rules.mp4         10-20秒
05_call_to_action.mp4 8-12秒
```

这样才能做到：

- 快速切换。
- 插播问题。
- 某一句生成失败时只重试这一句。
- 商品B可以边生成边进入预加载。

---

## 9. 实时问答流程

第一版不建议直接自动抓抖音弹幕。先做人工输入模拟：

```text
观众问题 -> 运营复制/输入 -> content_service生成回答 -> TTS -> 数字人片段 -> 插播队列
```

后续再接：

```text
弹幕采集 -> 清洗过滤 -> 意图识别 -> 商品知识检索 -> 回答生成 -> 审核/风控 -> TTS -> 数字人 -> 插播
```

### 9.1 回答原则

团购券直播必须避免乱说：

- 不知道就说“以页面券面规则为准”。
- 价格、有效期、预约、退款不能编。
- 不要承诺平台没有写的权益。
- 不要使用极限词，例如“全网最低”“绝对第一”“保证最好”。

---

## 10. 目录结构

建议先建一个最小项目：

```text
ai-live-mvp/
  README.md
  requirements.txt
  data/
    deals.csv
  assets/
    avatars/
      default.png
    deals/
      D001/
        1.jpg
        1.mp4
  output/
    audio/
    video/
    playlist/
  app/
    main.py
    models.py
    product_store.py
    content.py
    tts.py
    avatar.py
    playlist.py
    obs.py
    console.py
  scripts/
    generate_deal_assets.py
    run_demo.py
```

---

## 11. 核心接口设计

### 11.1 商品模型

```python
class Deal:
    deal_id: str
    merchant_name: str
    title: str
    price: str
    original_price: str
    package_items: str
    address: str
    business_area: str
    valid_time: str
    reservation_required: str
    holiday_policy: str
    refund_policy: str
    highlights: str
    forbidden_terms: str
```

### 11.2 话术片段

```python
class ScriptSegment:
    segment_id: str
    deal_id: str
    kind: str
    text: str
    priority: int
```

### 11.3 播放片段

```python
class PlaylistItem:
    item_id: str
    deal_id: str
    text: str
    audio_path: str
    video_path: str
    duration_ms: int
    status: str
```

### 11.4 服务接口

```python
def generate_script(deal: Deal) -> list[ScriptSegment]:
    ...

def synthesize_speech(segment: ScriptSegment) -> str:
    ...

def render_avatar_clip(audio_path: str, segment: ScriptSegment) -> str:
    ...

def preload_deal(deal_id: str) -> list[PlaylistItem]:
    ...

def switch_to_deal(deal_id: str) -> None:
    ...
```

---

## 12. 第一阶段实现步骤

### 阶段1：无模型版，先跑通链路

目标：不接大模型、不接数字人模型，先证明播放队列和商品切换成立。

要做：

- 建 `deals.csv`。
- 用模板生成话术。
- 用占位音频或系统TTS生成音频。
- 用固定视频或占位视频模拟数字人片段。
- 播放队列按句子播放。
- 能从商品A切到商品B。

验收：

- 导入3个团购券。
- 每个团购券生成5条话术。
- 能输出播放列表。
- A当前句结束后切B。

### 阶段2：接入TTS

目标：生成真实口播音频。

要做：

- 接入TTS。
- 为每条话术生成独立音频。
- 记录音频时长。

验收：

- 每条话术都有对应音频。
- 音频命名和商品、片段一一对应。
- 失败可重试，不影响其他片段。

### 阶段3：接入数字人生成

目标：生成数字人口播视频片段。

要做：

- 准备默认数字人形象。
- 输入音频，输出视频片段。
- 片段统一编码格式，便于OBS播放。

验收：

- 能生成至少一个商品的完整数字人口播片段。
- 视频和音频基本同步。
- 片段能被OBS正常播放。

### 阶段4：OBS联动

目标：让OBS播放系统输出内容。

要做：

- OBS设置媒体源或浏览器源。
- 输出当前播放片段路径。
- 输出当前商品信息卡片数据。

验收：

- OBS画面能看到数字人。
- OBS画面能看到商品卡片。
- 切商品时卡片和口播同步切换。

### 阶段5：人工问答

目标：运营输入问题，数字人插播回答。

要做：

- 控制台输入问题。
- 根据当前商品生成回答。
- 回答生成TTS和视频片段。
- 插入播放队列。

验收：

- 当前商品问题能回答。
- 问题回答不会打断当前句，而是在句子结束后插播。
- 回答不能编造券面规则。

---

## 13. 运行方式设计

第一版命令：

```bash
python app/console.py
```

控制台命令：

```text
list                     查看商品
preload D001             预热商品D001
switch D001              切换到商品D001
ask 周末能不能用？        插播问题
pause                    暂停
resume                   继续
status                   查看当前状态
quit                     退出
```

---

## 14. 风控和合规

必须做：

- 明确这是AI数字人或AI生成内容。
- 价格、库存、有效期、退款、预约规则以券面为准。
- 禁止编造门店权益。
- 禁止夸大疗效、绝对化宣传、虚假低价。
- 禁止自动抓取和处理平台数据时违反平台规则。
- 直播前准备人工接管方案。

建议在话术生成前做规则过滤：

```text
输入商品字段 -> 生成话术 -> 禁止词过滤 -> 规则校验 -> 输出
```

---

## 15. 验收标准

第一版MVP合格标准：

- 能导入不少于3个美食团购券。
- 每个券能生成不少于5条口播话术。
- 每条话术能生成音频或占位音频。
- 每条话术能关联一个视频片段或占位视频。
- 能按队列播放商品A。
- 能预热商品B。
- 商品A当前句结束后切到商品B。
- OBS能看到数字人画面和商品信息卡片。
- 运行30分钟不崩溃。
- 运营能手动暂停、切换、插播问题。

---

## 16. 不同版本路线

### 16.1 本周可做版本

```text
CSV商品库 + 模板话术 + 占位视频 + 播放队列 + OBS输出
```

目标：验证直播流程和商品切换。

### 16.2 两周版本

```text
CSV/SQLite + TTS + 数字人口播片段 + 控制台 + OBS
```

目标：能做内部演示。

### 16.3 一个月版本

```text
商品知识库 + 半实时TTS + 半实时数字人 + 人工问答 + OBS稳定推流
```

目标：小规模试播。

### 16.4 商用版本

```text
多商品预热 + 低延迟TTS + 实时数字人 + 弹幕接入 + 审核系统 + 监控告警 + 人工接管
```

目标：接近SaaS能力，但需要更强硬件和更长研发周期。

---

## 17. 下一步建议

建议现在直接从“阶段1：无模型版”开始搭建。

原因：

- 不需要先下载大模型。
- 不依赖显卡推理是否顺利。
- 可以最快验证商品切换、播放队列、OBS接入。
- 后续TTS和数字人模型都可以替换成真实实现。

下一步要创建的最小工程：

```text
ai-live-mvp/
  data/deals.csv
  app/models.py
  app/product_store.py
  app/content.py
  app/playlist.py
  app/console.py
  README.md
```

第一版先做到：

```text
加载商品 -> 生成话术 -> 生成播放队列 -> 模拟播放 -> 支持preload/switch
```

这样系统骨架正确，后面再把TTS和数字人模型接进去。
