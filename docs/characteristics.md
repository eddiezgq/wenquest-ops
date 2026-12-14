# 特性清单格式 / Characteristic list format（ADR-0038 38a）

一张图纸的全部检验特性（尺寸、形位公差、粗糙度、螺纹、技术要求）。来料、过程、最终检验和首件报告都从这一份清单取特性，
不重抄（ADR-0038 §2）。问渠 CAD 照这个格式导出（38c）；不用问渠 CAD 的企业用 Excel 模板或 QIF 3.0 文件导入。

All inspection characteristics of one drawing. Every inspection and the first article report take their
characteristics from this one list. WenQuest CAD exports it (38c); others import the Excel template or a QIF 3.0 file.

## JSON（`wqo-characteristics/1`）

```json
{
  "format": "wqo-characteristics/1",
  "part": {"code": "HSG-LS-U", "name": "上壳体", "drawing_no": "WQ-LS-U", "drawing_rev": "G5",
           "general_tolerance": "ISO 2768-m", "material": "HT250"},
  "characteristics": [
    {"no": "2", "kind": "diameter", "description": "针杆导套孔", "nominal": 12, "fit": "H7", "unit": "mm",
     "criticality": "major", "zone": "B3", "method": "最小二乘直径；塞规", "source": "drawing"},
    {"no": "1", "kind": "flatness", "description": "接合面 C", "tolerance": 0.02, "unit": "mm"},
    {"no": "4", "kind": "distance", "nominal": 200, "upper_dev": 0.1, "lower_dev": -0.1, "datums": ["C"]}
  ]
}
```

| 字段 / field | 说明 |
| --- | --- |
| `no` | 编号 = 图上的检验气泡号（和装配明细表的序号分开），一份清单里不重复 / balloon number, unique |
| `kind` | 特性类型，见下表 / see the table below |
| `nominal` | 名义值 / nominal |
| 公差（任选一种） | `lsl` / `usl`（上下限）；`upper_dev` / `lower_dev`（偏差）；`fit`（ISO 286 的 H 或 h，IT5–IT11，≤500 mm）；`tolerance`（形位公差值或粗糙度 Ra，公差带 0 到该值）；都没有时按 `part.general_tolerance`（ISO 2768-1 f/m/c/v，只用于线性尺寸） |
| `unit` | `mm`（默认）、`um`（粗糙度）、`in` |
| `datums` | 基准字母列表 / datum letters |
| `criticality` | `minor` / `major` / `critical` / `key`（同 QIF 的 CriticalityLevelEnum）；CC / SC 在检验规程里由人标 |
| `source` | `drawing`（默认）、`manual`、`ai_unchecked`（AI 从 PDF 读出、没人核对：清单不能接受，ADR-0038 §4） |
| `zone`、`view`、`method`、`note` | 图区、视图、建议的检验方法、备注 |

收件后每项加 `limits`：`{"lsl", "usl", "basis"}`，`basis` 写明上下限怎么来的（`limits`、`deviations`、`ISO 286 H7`、
`zone`、`general ISO 2768-m`、`attribute`）；算不出时 `basis: "unknown"` 并写 `reason`。**未知不判合格**（ADR-0038 §1.6）：
有未知上下限的清单可以接受，但检验规程发布不了，直到用新清单补上。

## 与 QIF 3.0 的对应 / mapping to QIF 3.0

元素名照 QIF 3.0 schema（`Characteristics` 部分：定义、名义、项三层，用 id 连起来）。

| JSON | QIF 3.0 |
| --- | --- |
| 一项特性 | `CharacteristicItems/*CharacteristicItem` → `CharacteristicNominalId` → `*CharacteristicNominal` → `CharacteristicDefinitionId` → `*CharacteristicDefinition` |
| `no` | `CharacteristicItem/CharacteristicDesignator/Designator`（没有时用 `Name`，再没有用 `id`） |
| `description` | `CharacteristicItem/Description`，或 `Name` |
| `criticality` | `CharacteristicDesignator/Criticality/LevelEnum`（MINOR、MAJOR、CRITICAL、KEY；UNDEFINED 不取） |
| `nominal` | `*CharacteristicNominal/TargetValue` |
| `upper_dev` / `lower_dev` | `*CharacteristicDefinition/Tolerance/MaxValue`、`MinValue`，`DefinedAsLimit` = false |
| `lsl` / `usl` | 同上，`DefinedAsLimit` = true |
| `tolerance`（形位） | `*CharacteristicDefinition/ToleranceValue` |
| `tolerance`（粗糙度） | `SurfaceTextureCharacteristicDefinition/RoughnessAverage` |
| `part.drawing_rev` | `Header/Version`（文件里有时） |
| `fit`、`unit`、`datums`、`zone`、`view`、`method`、`note`、`source` | QIF 没有对应元素：写成 `CharacteristicItem/Attributes/AttributeStr`，`name` = `wqo:<字段>`（`datums` 用逗号连）；问渠自己的文件读回不丢，别的软件会忽略 |

| `kind` | QIF 元素名前缀 | `kind` | QIF 元素名前缀 |
| --- | --- | --- | --- |
| diameter | Diameter | flatness | Flatness |
| radius | Radius | straightness | Straightness |
| length / width / height / depth | Length / Width / Height / Depth | circularity | Circularity |
| distance | DistanceBetween、DistanceFrom | cylindricity | Cylindricity |
| angle | Angle、AngleBetween、AngleFrom | line_profile / surface_profile | LineProfile / SurfaceProfile、PointProfile |
| thickness | Thickness | perpendicularity / parallelism / angularity | Perpendicularity / Parallelism / Angularity |
| chamfer | Chamfer | position | Position |
| roughness | SurfaceTexture | coaxiality / concentricity / symmetry | Coaxiality / Concentricity / Symmetry |
| thread | Thread | circular_runout / total_runout | CircularRunout / TotalRunout |
| note | UserDefined（及不认识的） |  |  |

导出（ADR-0041 41c）：特性清单 `GET /api/chars/lists/{id}/export.qif`；检验规程写成 QIF 检验计划
`GET /api/chars/specs/{id}/export.qif`（`Plan/OrderedPlanRoot`，每个要检的特性一步 `MeasureEvaluateSpecified`）；首件报告的
结果 `GET /api/fai/{id}/export.qif`（`Results/MeasurementResultsSet`，每项 `*CharacteristicMeasurement` 带 `Status` 与 `Value`）。
读入：三坐标的 QIF 结果文件 `POST /api/fai/{id}/import.qif`，按特性编号对上首件报告第 3 表，数值由问渠自己判定（不采信测量程序的
PASS / FAIL），文件里没有数值的仍是 unknown，报告里没有的编号只列出不收。

参考 / reference: [QIF 3.0 schema browser](https://qualityinformationframework.github.io/qif3-browser/)

## Excel 模板

问渠里“特性清单”页下载（`/api/chars/template.xlsx`）。工作表 `Characteristics`：第一行列标题（英文或中文都认：编号、类型、
说明、名义值、公差、单位、基准、关键度、图区、检验方法），一行一项。“公差”一列可写 `H7`、`±0.05`、`+0.018/0`、`0/-0.03`
或一个数值（形位公差、粗糙度）；也可以分开写“上偏差”“下偏差”或“上限”“下限”。类型可写英文或中文（直径、距离、平面度、
同轴度、粗糙度……）。工作表 `Part`：零件号、零件名称、图号、版次、一般公差、材料。

## 流程 / flow

1. 导入（Excel / QIF / JSON，问渠 CAD 推送也是 JSON）→ 草稿清单，逐项算出上下限；
2. 质量工程师看一遍，核对 AI 读出的项，**接受**（冻结；新图纸版次 = 新清单）；
3. 由清单生成**检验规程**草稿：每项特性写检验方法、量具、抽样、频次、记录方式，人标 CC / SC；
4. **签字发布**（本人口令）：冻结、存指纹；要改出新版本，新版本发布时旧版本自动废止；
5. **首件检验报告**（38b）：按已发布的规程开报告，填表 1、表 2，表 3 逐项填实测，代码判定；没有未知才能签字，导出 PDF / Excel。

手算核对：WQ-LS 缝纫机机壳（问渠第 186 轮演示零件）38 项特性从 Excel 导入，上下限与图纸逐项一致；其中 H7 / h7 由
ISO 286-1 表算出，与图上印的偏差一致（`tests/test_characteristics.py`）。
