"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import receipt, resource

# 签收专用路由先注册，固定路径优先于资源路由的动态 /{module} 匹配。
ROUTERS = [receipt, resource]
