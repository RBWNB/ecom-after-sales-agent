"""检查点版本与执行边界。未注册协议不可进入旧授权分支。"""
GRANT_VERSIONS = frozenset({3, 4, 5})
ACTION_VERSIONS = frozenset({4, 5})
SUPPORTED = GRANT_VERSIONS | {2}
