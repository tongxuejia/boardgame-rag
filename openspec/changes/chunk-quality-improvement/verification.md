# Verification

## 规格校验（实现前）

```powershell
openspec validate "chunk-quality-improvement" --strict
# Change 'chunk-quality-improvement' is valid
```

文档审查修订后复校（新增 H2 / M1 / M3 / M4 场景、短节合并措辞与 backlog BL-015）：

```powershell
openspec validate "chunk-quality-improvement" --strict
# Change 'chunk-quality-improvement' is valid
```

## 阶段 A：红灯记录（实现前）

命令：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_config.py tests/test_ingestion_structure.py tests/test_qdrant_store.py -q --tb=no -rf
# 16 failed, 17 passed in 2.00s
```

红灯明细（全部因功能未实现，无 `ImportError` / `NameError`）：

```
FAILED tests/test_config.py::test_low_quality_threshold_default_and_override - AttributeError: 'Settings' object has no attribute 'low_quality_max_han'
FAILED tests/test_ingestion_structure.py::test_figure_caption_noise_chunk_is_marked_low_quality - AssertionError: assert None is True
FAILED tests/test_ingestion_structure.py::test_body_chunk_with_figure_is_not_low_quality - AssertionError: assert None is False
FAILED tests/test_ingestion_structure.py::test_short_chunk_with_title_is_not_low_quality - AssertionError: assert None is False
FAILED tests/test_ingestion_structure.py::test_short_chunk_without_title_or_figure_is_not_low_quality - AssertionError: assert None is False
FAILED tests/test_ingestion_structure.py::test_downgraded_list_item_chunk_is_not_low_quality - AssertionError: assert None is False
FAILED tests/test_ingestion_structure.py::test_low_quality_threshold_is_configurable - AssertionError: assert None is True
FAILED tests/test_ingestion_structure.py::test_document_indexer_writes_low_quality_flag - assert None is True
FAILED tests/test_ingestion_structure.py::test_isolated_short_section_merges_into_previous_sibling - AssertionError: assert '第一章 總則 > 1.2 術語' not in ['第一章 總則', '第一章 總則 > 1.1 範圍', '第一章 總則 > 1.2 術語']
FAILED tests/test_ingestion_structure.py::test_isolated_short_section_merges_into_parent - AssertionError: assert '第一章 總則 > 1.1 範圍' not in ['第一章 總則', '第一章 總則 > 1.1 範圍']
FAILED tests/test_ingestion_structure.py::test_root_short_sections_are_not_merged - AssertionError: assert ['第一章 總則'] == ['第一章 總則', '第二章 流程']
FAILED tests/test_ingestion_structure.py::test_quantity_list_item_does_not_create_section - AssertionError: assert '150張牌：' not in ['遊戲配件', '150張牌：', '+2格']
FAILED tests/test_ingestion_structure.py::test_sentence_title_does_not_create_section - AssertionError: assert '遊戲結束時，最高分的玩家勝出。' not in ['遊戲概覽', '遊戲結束時，最高分的玩家勝出。']
FAILED tests/test_ingestion_structure.py::test_halfwidth_sentence_title_does_not_create_section - AssertionError: assert '遊戲結束時，最高分的玩家勝出!' not in ['遊戲概覽', '遊戲結束時，最高分的玩家勝出!']
FAILED tests/test_qdrant_store.py::test_query_excludes_low_quality_chunks - AssertionError: assert {'圖註噪聲', '正常乙', '正常甲'} == {'正常乙', '正常甲'}
FAILED tests/test_qdrant_store.py::test_query_exclusion_keeps_game_isolation - AssertionError: assert ['甲游戏正文', '甲游戏噪声'] == ['甲游戏正文']
```

实现前即为绿的边界保护测试（行为本应保持不变，不属于红灯）：`test_short_section_without_sibling_or_parent_stays_alone`、`test_numbered_and_colon_titles_still_create_sections`、`test_query_keeps_chunks_without_flag`、`test_abstract_quantifier_title_still_creates_section`、`test_query_falls_back_to_low_quality_when_all_low_quality`。

说明：

- `test_low_quality_threshold_is_configurable` 在标记实现后还会校验 `split_sections` 的阈值参数，红灯阶段先停在断言 `None is True`。
- `test_query_falls_back_to_low_quality_when_all_low_quality` 实现前即绿：查询尚未排除低质量切块时，本游戏全部切块自然被返回。实现排除后它必须继续通过，用来拦住「全部为低质量时返回空结果」的错误实现；排除本身由 `test_query_excludes_low_quality_chunks` 与 `test_query_exclusion_keeps_game_isolation` 两个红灯用例守住。

## 阶段 A 补充（文档审查后新增与改写，实测）

文档审查后新增 4 个测试、改写 2 个测试，已随上面的全量红灯命令重跑，实测结果如下：

| 测试 | 实测 | 对应场景 |
| --- | --- | --- |
| `test_short_chunk_without_title_or_figure_is_not_low_quality` | red | `document-ingestion:52` |
| `test_downgraded_list_item_chunk_is_not_low_quality` | red | `document-ingestion:56` |
| `test_halfwidth_sentence_title_does_not_create_section` | red | `document-ingestion:75` |
| `test_abstract_quantifier_title_still_creates_section` | green（边界保护） | `document-ingestion:83` |
| `test_query_falls_back_to_low_quality_when_all_low_quality`（改写） | green（见上方说明） | `rule-retrieval:12`、`rule-retrieval:24` |
| `test_query_exclusion_keeps_game_isolation`（改写） | red | `rule-retrieval:20` |

原 `test_query_returns_empty_when_all_low_quality` 已随回退方案删除。

## 场景映射：document-ingestion

spec 位置写作 `文件:行号`。阶段 A 的 `red` / `green` 原始记录保留在上方两节，本节状态为阶段 B 闸门后的最终状态：`covered` = 有测试覆盖且闸门通过。

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `document-ingestion:8` 按章节边界切块 | unit | `test_ingestion_structure.py::test_section_tree_levels_and_paths`、`test_long_section_is_split_with_same_path` | covered | 阶段 B 全量 pytest |
| `document-ingestion:12` 根级章节不合并 | unit | `test_ingestion_structure.py::test_root_short_sections_are_not_merged` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:19` 相邻短节合并 | unit | `test_ingestion_structure.py::test_adjacent_short_sections_are_merged` | covered | 阶段 B 全量 pytest |
| `document-ingestion:23` 孤立短节并入兄弟节 | unit | `test_ingestion_structure.py::test_isolated_short_section_merges_into_previous_sibling` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:27` 孤立短节并入父节 | unit | `test_ingestion_structure.py::test_isolated_short_section_merges_into_parent` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:31` 无处可并时保持独立 | unit | `test_ingestion_structure.py::test_short_section_without_sibling_or_parent_stays_alone` | covered | 阶段 A 已绿（边界保护），阶段 B 仍绿 |
| `document-ingestion:40` 图注噪声块被标记 | unit | `test_ingestion_structure.py::test_figure_caption_noise_chunk_is_marked_low_quality`、`test_document_indexer_writes_low_quality_flag`（仍被写入） | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:44` 正文块夹图片不被标记 | unit | `test_ingestion_structure.py::test_body_chunk_with_figure_is_not_low_quality` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:48` 带标题的短块不被标记 | unit | `test_ingestion_structure.py::test_short_chunk_with_title_is_not_low_quality` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:52` 无标题且无图片的短块不被标记 | unit | `test_ingestion_structure.py::test_short_chunk_without_title_or_figure_is_not_low_quality` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:56` 被降级的清单项块不被标记 | unit | `test_ingestion_structure.py::test_downgraded_list_item_chunk_is_not_low_quality` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:60` 阈值来自配置 | unit | `test_ingestion_structure.py::test_low_quality_threshold_is_configurable`、`test_config.py::test_low_quality_threshold_default_and_override` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:67` 配件清单项不生成章节 | unit | `test_ingestion_structure.py::test_quantity_list_item_does_not_create_section` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:71` 效果数值行不生成章节 | unit | `test_ingestion_structure.py::test_quantity_list_item_does_not_create_section`（合并 `+2格`） | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:75` 整句正文不生成章节 | unit | `test_ingestion_structure.py::test_sentence_title_does_not_create_section`、`test_halfwidth_sentence_title_does_not_create_section` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `document-ingestion:79` 编号章节标题仍生成章节 | unit | `test_ingestion_structure.py::test_numbered_and_colon_titles_still_create_sections` | covered | 阶段 A 已绿（边界保护），阶段 B 仍绿 |
| `document-ingestion:83` 抽象量词标题仍生成章节 | unit | `test_ingestion_structure.py::test_abstract_quantifier_title_still_creates_section` | covered | 阶段 A 已绿（边界保护），阶段 B 仍绿 |
| `document-ingestion:87` 冒号结尾的真实标题仍生成章节 | unit | `test_ingestion_structure.py::test_numbered_and_colon_titles_still_create_sections` | covered | 阶段 A 已绿（边界保护），阶段 B 仍绿 |

## 场景映射：rule-retrieval

| 场景 | 层级 | 覆盖测试/方式 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| `rule-retrieval:8` 低质量切块不占用名额 | unit | `test_qdrant_store.py::test_query_excludes_low_quality_chunks` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `rule-retrieval:12` 全部为低质量时回退返回 | unit | `test_qdrant_store.py::test_query_falls_back_to_low_quality_when_all_low_quality` | covered | 阶段 A 已绿（回退行为），阶段 B 仍绿 |
| `rule-retrieval:16` 未标记的既有切块仍可检索 | unit | `test_qdrant_store.py::test_query_keeps_chunks_without_flag` | covered | 阶段 A 已绿（边界保护），阶段 B 仍绿 |
| `rule-retrieval:20` 排除不影响游戏隔离 | unit | `test_qdrant_store.py::test_query_exclusion_keeps_game_isolation` | covered | 阶段 A 红灯 → 阶段 B 转绿 |
| `rule-retrieval:24` 回退不影响游戏隔离 | unit | `test_qdrant_store.py::test_query_falls_back_to_low_quality_when_all_low_quality`（含 `game-b` 正常切块） | covered | 同 `rule-retrieval:12` |

## 阶段 B：实现后验收

实现范围：`app/config.py`（`low_quality_max_han`）、`app/ingestion/sections.py`（清单项与整句标题降级）、`app/ingestion/chunker.py`（低质量标记 + 孤立短节合并 + 根级不并）、`app/ingestion/indexer.py`（写入 `low_quality` payload）、`app/storage/qdrant_store.py`（查询级排除 + 回退）、`.env.example` 与 `README.md`（配置说明）。

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_config.py tests/test_ingestion_structure.py tests/test_qdrant_store.py -q --tb=short -rf
# 33 passed in 3.86s
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short -rf
# 190 passed, 1 warning in 99.58s
```

```powershell
openspec validate "chunk-quality-improvement" --strict
# Change 'chunk-quality-improvement' is valid
```

```powershell
openspec validate --all --strict
# Totals: 9 passed, 0 failed (9 items)
```

阶段 A 的 16 个红灯用例全部转绿，5 个边界保护用例保持绿；系统内无 `gap` 场景，`integration` / `browser` / `manual` 场景为 0（本次 change 的 spec 场景全部可 unit 覆盖）。

## 阶段 B：集成验证（隔离数据目录）

重新入库在系统临时数据目录进行，不读写项目 `data/` 下的 qdrant 与 sqlite：

```powershell
.\.venv\Scripts\python.exe openspec\changes\chunk-quality-improvement\evidence\reindex_sample.py
# chunks=39 written=39 low_quality=1 han_lt_80=12
#   LOW b928be6f-7bd1-5bdf-9fc6-a1e61c771137 p3-3 han=13 path='遊戲設置 > 每位玩家拿取：'
# CHECK '150張牌' matched=1 low_quality=False path='CARPE DIEM > 遊戲配件'
# CHECK '按旗幟紀錄表的排名行動' matched=1 low_quality=False path='●噴泉 > 計分' han=317
# === G1_raw top_k=5 best_dense=0.5111 目标切块排名=5
```

改造前基线（复制项目 `data/qdrant` 的副本，48 块、无低质量标记）：

```powershell
.\.venv\Scripts\python.exe scripts\retrieval_experiment.py `
  --game-id 37d613f8caa94543946ee33038739bbb `
  --raw "如果有4个玩家，每个玩家的起始资源是什么" --top-k 5 8 `
  --json eval\retrieval-experiment-20261214-chunk-quality-before.json
# === G1_raw top_k=5 best_dense=0.5327 目标切块排名=None（top_k=10 时才第 9）
```

对照结果（详见 `eval/retrieval-experiments.md` 新增小节与两份 JSON）：

| 项 | 改造前 | 改造后 |
| --- | --- | --- |
| 切块数 | 48 | 39 |
| 有效汉字 < 80 的块 | 15 | 12 |
| 低质量标记块 | 无该字段 | 1（33 字图注噪声） |
| 目标切块（p3，405 汉字）原始问法 `top_k=5` 排名 | 未进（`top_k=10` 第 9） | **5（0.4917）** |
| 目标切块归一化 `top_k=5` 排名 | 未进（`top_k=8` 第 6） | **3（0.4889）** |
| `150張牌` 清单块 | 入库、无标记 | 入库、`low_quality=false` |
| 第 8 页 47 字计分说明 | 独立 38 汉字块 | 并入「●噴泉 > 計分」317 汉字块，`low_quality=false` |

目标切块新 ID 为 `76d3bf0b-e631-5dce-a54f-05e8e979f38c`（改造前 `e90cc3ea-…`），切块构成变化导致 ID 变化。

### 人工核对切块构成

网页只显示每份资料的 `chunk_count`，看不到切块本身，因此补了只读导出脚本
`scripts/dump_chunks.py`（只做「解析 → 章节树 → 切块」，不写 Qdrant、不改 `data/`、不加载 embedding）：

```powershell
.\.venv\Scripts\python.exe scripts\dump_chunks.py --pdf data\origins\37d613f8caa94543946ee33038739bbb
# 章节树：43  '●噴泉 > 計分階段'  父='●噴泉'  <-- 低于下限
# 切块：#25 p8-8 汉字=317 '●噴泉 > 計分'
# 汉字合计：章节正文 6036 / 切块 6036
```

短节合并的核对判据：章节树里低于 `CHUNK_MIN_TOKENS` 的非根级短节，在切块列表中不再出现同名
`section_path`，其正文出现在「上一个达标兄弟节」或父节的切块 text 内；根级短节（如 3 字的
「得分牌」块）按设计保持独立，属于已知限制。

顺带修正一处实现隐患：`_merge_short_sections` 原先就地扩展被并入章节的 `regions`，同一棵章节树
被切两次时短节正文会重复进入切块；改为返回重建的章节对象后，`汉字合计` 在解析/章节树/合并/切块
四层均为 6036，无重复也无丢失（`pytest` 190 passed 复跑通过）。

## 阶段 B：浏览器验收（正式数据）

正式数据已删旧重传：12 张原图一次性上传，校验和不变（`4903ec85…`），切块 48 → **39**。
驱动方式为 headless Edge + CDP，脚本存于 `evidence/browser_shots.mjs`，截图与观测如下。

| 证据 | 截图 | 观测结果 |
| --- | --- | --- |
| 重新入库 | `evidence/01-document-39-chunks.png` | 资料卡片显示 `39 个切块 · 校验和 4903ec8561f1…` |
| 4 人问法 | `evidence/02-answer-4-players.png` | 识别为「本次游戏：活在当下」，回答给出 8/9/10/11 分；来源含「第 3 页 · 遊戲設置 > 每位玩家拿取」 |
| 资料外问法 | `evidence/03-refusal-out-of-scope.png` | 返回「资料库中没有找到相关规则，无法回答这个问题。」 |
| 游戏隔离 | `evidence/04-game-isolation.png` | 切到「卡卡颂」后同一问法被拒答，`本次游戏：卡卡颂`，未串用「活在当下」的资料 |

补充：`卡卡颂` 的 2 块资料仍是旧切块（无 `low_quality` 字段），不影响本次验收；若要标记全覆盖，需同样删掉重传。



