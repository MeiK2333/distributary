"""视图透传约定：API 输出 schema 的每个字段都必须被视图映射函数透传。

来源：消融实验中复现的失败模式——给 status.json 加字段时只改 schema 与
worker，漏改视图的 `_status_out`，字段永远为 None。固化为测试。
"""

import inspect

from distributary.api.views import generator_runs
from distributary.core import schemas


def test_status_out_passthrough_covers_all_schema_fields() -> None:
    out_fields = set(schemas.GeneratorRunStatusOut.model_fields)
    source = inspect.getsource(generator_runs._status_out)
    missing = [name for name in out_fields if name not in source]
    assert not missing, f"_status_out 未透传 GeneratorRunStatusOut 字段：{missing}"
