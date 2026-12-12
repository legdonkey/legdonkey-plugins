# media-review

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

在 Claude Code、Codex 和 Pi 中审查视频或录音的人。配置服务时在本机浏览器操作，不需要在对话里提供 API Key。

## Product Purpose

给日常音视频审查设定首选模型，管理 Google 和 OpenAI 各自的 API Key。配置一次，后续从命令行或技能调用时使用同一选择。

## Operating Context

沿用 bailian-tts 本机工作台的设置方式。桌面优先，兼容窄窗口。界面使用简体中文，保留模型 ID 和服务的原名。

## Capabilities and Constraints

优先在本机压缩和转码，长文件与切换服务需要用户确认。让用户知道文件将发给谁；缺 Key 和请求失败不属于格式不兼容。来源和掩码足以区分 Key，不回显原文。保存配置不需要调用模型。
