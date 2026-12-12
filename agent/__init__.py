"""贯穿实例的 Agent 服务包。

结构分三层：model_client 是唯一的模型调用层（统一接入形状），tools 是
工具注册表，service 是与框架无关的回合循环。app 提供 HTTP 入口，
adk_agent 把同一个循环接进 Google ADK 与 Agent Runtime。
"""
