"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import cross_module, inbound_approval, resource

# 入站核准含 /api/inbound_approval/orders/... 等静态子路径，
# 必须排在资源动态路由 /api/{module}/{entry_id} 之前注册。
ROUTERS = [cross_module, inbound_approval, resource]
