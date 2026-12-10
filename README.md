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
