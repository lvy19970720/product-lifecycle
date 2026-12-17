# {{title}}

- 日期：{{date}}
- 发布标识：{{release_id}}
- 制品：{{artifact}}
- 意图：{{intent}}
- 当前结论：{{status}}
- 停止位置：{{stop_position}}

> 使用说明：由 `scripts/operations.py release` 生成。没有生产环境回执不得标记为“已部署”，没有上线后观察数据不得标记为“已验证”；生产发布、回滚与数据修复需分别获得明确授权，本流程只记录授权的隔离演练调用，生产调用数必须为零。

## 1. 发布前检查

{{preflight}}

## 2. 授权与版本匹配

{{authorization}}

## 3. 阶段状态

{{states}}

## 4. 阻塞项与回滚

{{blockers}}

## 5. 替身调用与副作用

{{calls}}
