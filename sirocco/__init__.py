"""Sirocco —— 主机加速器（Switch/PS/Xbox 零配置加速）。

模块划分：
  config        配置读写、自动探测、内核/订阅来源查找
  netinfo       网卡/IP/MAC 探测、空闲 IP、ARP 扫描与主机发现
  subscription  订阅导入/刷新/缓存（data/profile.yaml）
  corefetch     下载/检查 mihomo 内核与 geodata（core/）
  mihomo        由订阅 profile 生成边车配置并管理其生命周期参数
  supervisor    三个子进程（mihomo / relay / dhcp racer）的启动、停止、状态
  serve         本地控制台 API + 静态页面
  proc          无控制台窗口的子进程封装
  topology      同局域网旁路由 / 热点（预留）
"""
__version__ = "0.2.1"
