# 楼层平面图 SVG 导入器

把一层楼的约定图层转换成 UTF-8 JSON。运行环境为 Python 3.11 或更新版本，只使用标准库。所有示例和编号均为虚构，导入过程在本地完成。

## 运行与复核

在仓库根目录运行

```sh
python3 floor_import.py examples/floor.svg --catalog examples/units.json --out local-floor.json
python3 -m unittest -v
```

可用浏览器直接打开 `examples/floor.svg`。首次运行生成的 `local-floor.json` 应与 `examples/floor.json` 一致。第二条命令会核对两间房、两个标注、两个工位、一条通道和一块公共区域，并测试错误输入。

复核未知编号时，把单独的 `only-A01.json` 写成 `["A01"]`，用它替换命令中的 `--catalog` 参数。程序应返回退出码 2，并报告 `units/A02：系统中不存在空间单元 A02`。成功返回 0。失败时保留原有输出文件。

## 设计师导出约定

每个 SVG 对应一层楼。根元素使用标准 SVG 命名空间，必须设置有效的 `viewBox="minX minY width height"`。根下放置下表中的五个 `g` 分组。图形直接放在相应组内，所有 SVG id 在本文件内唯一，区分大小写。可以保留颜色、线宽等展示属性。请把变换、曲线、嵌套组和多段文字展开成下表中的基本图形，移除 CSS。文本锚点使用普通水平文字的基线坐标。

| 图层 id | 图元 | 输入约定与输出 |
|---|---|---|
| `units` | polygon / 直角 rect | 图元 id 等于系统空间编号。每个空间输出 `id, polygon`。|
| `labels` | text | 每个空间一条房名。id 默认为 `label-空间编号`，也可用唯一 id 并显式写 `data-unit`。输出 `id, unitId, text, position, anchor`。|
| `desks` | circle | 圆心 `cx,cy` 为工位点，半径用于画图。输出 `id, position`。可用 `data-unit` 追加本图所属空间的 `unitId`。|
| `corridors` | polygon / 直角 rect | 展示用通道，输出 `id, polygon`。|
| `common` | polygon / 直角 rect | 展示用公共区域，输出 `id, polygon`。|

后三个分组可以为空。一个文件至少包含一个空间。空间、通道与公共区域用无孔的简单多边形表示。顶点沿边界顺序输入，闭合边由末点连回首点，重复书写的闭合终点会被移除。脚本核对坐标成对、顶点数、有限数值、重复顶点及面积。设计方负责确认轮廓没有交叉，工位的空间归属由显式编号决定。SVG 文件上限 8 MiB。

## JSON v1 与坐标

顶层 `schemaVersion` 为整数 1。`canvas` 含正数 `width`、`height`，以及 `unit`、`origin`、`sourceOrigin`。其余五个顶层字段为上表列出的数组，条目在各自图层内保持输入顺序。

坐标单位为 **SVG 用户单位**（`svg-user-unit`）。原点为 **viewBox 左上角**（`top-left`），X 向右、Y 向下。画布宽高取 viewBox 的宽高。所有 `position` 和 `polygon` 顶点均为 JSON 数值对 `[x,y]`，以源坐标减去 `sourceOrigin=[minX,minY]` 得到，不按页面的 CSS 尺寸缩放。示例的 viewBox 为 `100 50 800 600`，A01 的首点 `[140,90]` 写入 JSON 为 `[40,40]`。需叠回原始 SVG 时，加回 `sourceOrigin`。

`labels[].position` 是文本锚点，`anchor` 可取 `start`、`middle` 或 `end`。通道与公共区域仅展示，可使用独立编号。接口无单位换算或计租面积推算。

## 接入空间系统

命令行通过 `--catalog` 接受本层可用空间编号的 JSON 字符串数组。服务端可调用 `import_floor(svg_text, known_units)`，其中 `known_units` 为该组织、站点和楼层有权限使用的有效编号集合。请由调用方按租户与站点权限读取有效且未软删除的空间单元，并将同一快照传入，无需导出会员信息。该函数只返回数据，业务库事务由调用方管理。识别到未知空间、重复 id、错误的房名关联或不支持的几何时会抛出 `ImportErrorDetail`。
