"""业务路由汇总：固定业务接口先于通用资源路由注册，避免动态路径冲突。"""
from __future__ import annotations

from app.routers import bottles, business, resource

# 顺序很重要：/api/{module} 是通配路由，固定前缀必须排在它前面。
ROUTERS = [business, bottles, resource]
