# vLLM-Ascend Triton 算子看板

[在线查看](https://shyra1n.github.io/vllm-ascend-triton-monitor/)

GitHub Actions 每小时第 17 分钟计划读取官方 main，也可从 Actions 手动运行。成功后更新 GitHub Pages，已打开的页面每分钟检查一次源码版本。定时运行可能受 GitHub 队列影响。

扫描器仅解析源码，不安装或执行上游模型代码。分母为有生产启动或入口替换证据的 Triton kernel。CPU UT 与 NPU E2E 分别展示测试函数到 kernel 的静态路径，不能推断运行通过率、分支覆盖或设备精度。

## 本地生成

```sh
git clone --depth 1 --branch main https://github.com/vllm-project/vllm-ascend.git upstream
python monitor.py --repo upstream --out site
```

在浏览器打开生成的 HTML 即可。云端更新无需本地程序或 Codex 在线。

## 调用与 PR 口径

实现目录以仓库相对前缀 `vllm_ascend/ops/triton/` 判定。目录外的生产 kernel 保留在清单，可单独筛选。生产调用图是按函数解析的静态代表路径，最多 10 个节点，动态分派和运行次数未知。路径中可定位的函数链接到扫描提交。

PR 面板每轮分页枚举上游所有开放 PR，包含 Draft。规范目录 Python 文件或 main 已识别 kernel 文件的改动直接列为候选。其他生产 Python 改动文件按 PR head 精确读取，通过 AST 识别 Triton JIT 装饰器和导入别名。按不可变 SHA 与路径缓存已判定文件，预算充足时遍历所有剩余文件。API 配额、采集时间或源码解析受限时公布待复核 PR 数。候选文件不代表已经启动过 kernel。扫描不会检出或执行 PR 代码。

CI 来自 head 提交的 GitHub statusCheckRollup。检视结论、待检视人、ShyRa1n 的公开 PR review 和参与的行内线程分别展示。线程最后发言者只用于辅助跟进。CODEOWNERS 来自 PR base 提交，按最后一条匹配规则为准，组内批准仅按能识别的 GitHub 用户检视记录判断。团队成员及分支保护的最终合并条件需在 GitHub 确认。
