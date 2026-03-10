from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List
import uvicorn

# 创建 FastAPI 实例
app = FastAPI(title="测试接口", description="一个简单的 FastAPI 测试脚本", version="1.0.0")

# 模拟数据库（使用内存中的字典）
items_db = {}
counter = 0

# 定义数据模型
class Item(BaseModel):
    name: str
    description: Optional[str] = None
    price: float
    tax: Optional[float] = None

class ItemResponse(Item):
    id: int

# 根路径
@app.get("/")
async def root():
    return {"message": "欢迎使用 FastAPI 测试接口"}

# 获取所有项目（支持分页和搜索）
@app.get("/items/", response_model=List[ItemResponse])
async def get_items(
    skip: int = Query(0, description="跳过的数量"),
    limit: int = Query(10, description="返回的最大数量"),
    name: Optional[str] = Query(None, description="按名称模糊搜索")
):
    result = []
    for item_id, item in items_db.items():
        if name and name.lower() not in item.name.lower():
            continue
        result.append({"id": item_id, **item.dict()})
    return result[skip: skip + limit]

# 获取单个项目
@app.get("/items/{item_id}", response_model=ItemResponse)
async def get_item(item_id: int):
    if item_id not in items_db:
        raise HTTPException(status_code=404, detail="项目不存在")
    item = items_db[item_id]
    return {"id": item_id, **item.dict()}

# 创建新项目
@app.post("/items/", response_model=ItemResponse, status_code=201)
async def create_item(item: Item):
    global counter
    counter += 1
    items_db[counter] = item
    return {"id": counter, **item.dict()}

# 更新项目
@app.put("/items/{item_id}", response_model=ItemResponse)
async def update_item(item_id: int, item: Item):
    if item_id not in items_db:
        raise HTTPException(status_code=404, detail="项目不存在")
    items_db[item_id] = item
    return {"id": item_id, **item.dict()}

# 删除项目
@app.delete("/items/{item_id}")
async def delete_item(item_id: int):
    if item_id not in items_db:
        raise HTTPException(status_code=404, detail="项目不存在")
    del items_db[item_id]
    return {"message": "项目已删除"}

# 健康检查
@app.get("/health")
async def health():
    return {"status": "ok"}

# 自定义文档
@app.get("/info")
async def info():
    return {
        "app_name": app.title,
        "description": app.description,
        "version": app.version
    }

if __name__ == "__main__":
    # 直接运行脚本时启动服务器
    uvicorn.run("t1:app", host="127.0.0.1", port=8000, reload=True, use_colors=True)