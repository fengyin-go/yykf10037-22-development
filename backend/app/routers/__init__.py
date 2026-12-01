"""业务路由汇总：通用资源路由 + 跨模块协同路由。"""
from __future__ import annotations

from app.routers import cross_module, patrol_clearance, resource

# 含固定路径的模块要先注册，通用资源路由 /{module} 放最后。
ROUTERS = [patrol_clearance, cross_module, resource]