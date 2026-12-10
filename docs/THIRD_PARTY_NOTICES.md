# 第三方组件与资产说明

## tianai-captcha

- 项目：dromara/tianai-captcha
- 版本：1.5.6
- 许可证：Apache License 2.0
- 后端依赖：`cloud.tianai.captcha:tianai-captcha:1.5.6`
- 来源：<https://github.com/dromara/tianai-captcha>、<https://gitee.com/dromara/tianai-captcha>

前端 `tac` 资产由同 tag 的 `tianai-captcha-web-sdk` 源码构建，构建时补充 `sass@1.77.8`：

```text
web/public/vendor/tianai/tac/js/tac.min.js
  sha256 c69f9f00fee70e6571886bc216129f4dbb15b5b5a362aace1c4059122bbab190
web/public/vendor/tianai/tac/css/tac.css
  sha256 daf8f79f8f04d09f24afd24a556e169b0dbdd1b84d560273d8f54ec50f66beeb
web/public/vendor/tianai/tac/images/dun.jpeg
  sha256 d9178a8c4cca36e3df6c3acd7e895ce9d34dd60ef3f1cf4a70c94d4324ed96e7
```

后端 core jar（Maven Central）的校验值供依赖核对：

```text
tianai-captcha-1.5.6.jar
  sha256 42f156d54c5344962d27e390695f74abb08c6c8a00723f4f467b109f0b37dbe3
```

## 资源授权提醒

Apache-2.0 覆盖仓库代码；core jar 内还包含默认背景图 `META-INF/cut-image/resource/1.jpg`、滑轨模板和 `SIMSUN.TTC` 字体资源。对外分发前应确认这些图片/字体的再分发授权，尤其是 `SIMSUN.TTC`。本项目登录只用 SLIDER，不加载字体，但 jar 仍会携带该资源。

## 其他

本文件只记录本轮新增的登录验证码依赖；项目原有依赖及其许可证不在此重复。
