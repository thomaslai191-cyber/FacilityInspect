#!/usr/bin/env python3
"""
Local Area Network Device Discovery Script
--------------------------------------------
Purpose: Discover devices on the same LAN using only Python standard library.
Constraints: read-only, no scanning beyond /24 subnet, no exploit/scripts,
no password guessing, no SNMP community brute force, no write-type Modbus func codes.
Output: CSV with IP/MAC/OUI/hostname/open_ports/suspected_type
"""

import argparse
import csv
import ipaddress
import socket
import time
import struct
import re
import subprocess
import sys
import concurrent.futures
from collections import defaultdict
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):      # 12-07 维护者 抓到：默认 cp1252 控制台下中文 print 直接 UnicodeEncodeError
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ---------- helpers ----------

def parse_subnet(cidr_str):
    """Parse CIDR and return network, broadcast, host list."""
    net = ipaddress.ip_network(cidr_str, strict=False)
    return net.network_address, net.broadcast_address, list(net.hosts())

def get_local_ip():
    """Get the machine's primary IPv4 address on the LAN."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def ping_host(ip, timeout=1):
    """True 只在这台机器真的回了 ICMP echo 时。

    **12-07 实测的坑**：Windows 对局域网里不存在的 IP，会收到网关代发的
    `Destination host unreachable`，统计行照样写 `Received = 1`、退出码 0。
    旧实现只看退出码 => 死 IP 一律判活 => 每台再白跑 12 次 TCP 探测（12 秒），
    /24 扫描因此从"几十秒"变成"几分钟"，而且候选名单里全是幽灵。
    现在：必须看到 `TTL=` 才算活；看到 unreachable / timed out / 无法访问 直接判死。
    """
    win = sys.platform.startswith("win")
    args = ["ping", "-n" if win else "-c", "1", "-w", str(int(timeout * 1000)), str(ip)]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout + 2.0)
    except Exception:
        return False
    out = (r.stdout or "") + (r.stderr or "")
    if re.search(r"(?i)(destination host unreachable|unreachable|request timed out|"
                 r"could not find host|无法访问|请求超时|找不到主机)", out):
        return False
    return bool(re.search(r"(?i)ttl=", out))


def arp_lookup(ip):
    """Attempt ARP lookup; return MAC address or None."""
    try:
        param = "-a" if sys.platform.startswith("win") else "-n"
        result = subprocess.run(
            ["arp", param, str(ip)],
            capture_output=True, text=True, timeout=2
        )
        # Parse ARP output for MAC
        for line in result.stdout.splitlines():
            if ip in line:
                # Windows: "<服务器IP>     ..." 
                # Linux: "? (<服务器IP>) at ..."

                # Try to extract MAC
                parts = line.split()
                # Look for hex-like patterns
                for i, p in enumerate(parts):
                    if ":" in p or (len(p) == 12 and all(c in "0123456789abcdef" for c in p.lower())):
                        return p
        return None
    except Exception:
        return None

def tcp_probe(ip, port, timeout=1):
    """返回 (是否连上, 横幅文本)。

    **12-07 修掉的致命 bug**：旧代码只有 `recv` 到横幅才算端口开放，而 Modbus TCP
    服务器（含 RS485 网关）接受连接后**不会主动发任何东西**，必须客户端先请求。
    结果就是：扫出来的候选清单里**永远没有 Modbus 设备** —— 正好把这个功能要打的目标
    全部漏掉。现在连上即算开放，横幅只用于顺手取主机名。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((str(ip), port))
        banner = b""
        try:
            s.settimeout(0.2)          # 只等一下下，不等就当作"开着但没横幅"
            banner = s.recv(1024)
        except Exception:
            banner = b""
        s.close()
        return True, banner.decode(errors="replace").strip()
    except Exception:
        return False, ""


def mdns_query(ip, port=5353):
    """Send a simple mDNS query via UDP."""
    try:
        # mDNS query for "_services._dns-sd.multi.local"
        query = struct.pack(">I", 0x8180)  # flags: standard query, recursion desired
        query += struct.pack(">H", 0x0001)  # QDCOUNT = 1
        query += struct.pack(">H", 0x0000)  # ANCOUNT = 0
        query += struct.pack(">H", 0x0000)  # NSCOUNT = 0
        qname = b"_services._dns-sd.multi.local"
        qtype = struct.pack(">H", 0x0021)  # TXT type
        qclass = struct.pack(">H", 0x0001)  # IN class
        query += qname + qtype + qclass
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1)
        s.sendto(query, (str(ip), port))
        data, _ = s.recvfrom(4096)
        s.close()
        return data
    except Exception:
        return b""

def extract_oui(mac):
    """Extract OUI (first 3 octets) from MAC address."""
    if not mac:
        return None
    mac_clean = mac.replace(":", "").replace("-", "").replace(".", "").lower()
    if len(mac_clean) >= 6:
        return mac_clean[:6]
    return None

def classify_device(ip, open_ports, mdns_name=""):
    """Classify device based on ports and mDNS name."""
    # RS485→WiFi gateway: common Modbus ports
    if any(p in [502, 50200] for p in open_ports):
        return "RS485→WiFi 网关 (Modbus TCP)"
    # ESP32: mDNS name contains esp32/esp_, ports 80/3232
    if "esp32" in mdns_name.lower() or "esp_" in mdns_name.lower():
        return "ESP32 板"
    if 80 in open_ports or 3232 in open_ports:
        return "ESP32 / Web 设备"
    # Daikin BRP069: port 80 with specific path
    if 80 in open_ports:
        return "Daikin 空调模块 (需路径实测)"
    # Unknown
    return "未知设备"

# ---------- mDNS / DNS-SD（12-07 新增，默认开）----------
# 为什么不再用上面那个手写 mdns_query：它把点分域名直接当 qname 发（DNS 要求"长度字节+标签"编码），
# 而且把 qtype 放在 4 字节 flags 之后，服务端不会应答 —— 12-07 实测对自己这台机返回 b''，
# 也就是说这条路径从来没产出过任何东西。现在走 python-zeroconf（PyPI 包名 zeroconf，
# 项目名 python-zeroconf；★743、纯 Python、最近推送 2026-12-01）。
# 服务类型**不写死清单**：现场用 `_services._dns-sd._udp.local` 全量枚举，
# 把厂里真实广播出来的名字原样记进交付，避免照抄网上列表导致"扫不到却以为没设备"。

MDNS_ENUM_TIMEOUT = 3.0      # 秒；一轮枚举的耐心上限


def mdns_enumerate(seconds=None):
    """枚举本机网段内广播出来的 DNS-SD 服务类型与实例。

    不写死类型清单：先浏览 `_services._dns-sd._udp.local.`（DNS-SD 的元查询）拿到
    现场真实广播的类型，再逐类型浏览实例。zeroconf 0.154 的同步 API 没有
    `service_types()`，所以这里用 ServiceBrowser 拿 PTR —— 上一版我按 `TypeListener`
    写，那个类在 0.154 里根本不存在，ImportError 被 except 吞掉后直接报
    `backend=unavailable`（12-07 实测），看起来像"没设备"，其实是代码错。
    """
    out = {"types": [], "instances": [], "backend": "unavailable"}
    try:
        from zeroconf import ServiceBrowser, ServiceListener, Zeroconf
    except ImportError as e:
        out["note"] = "未安装 zeroconf（pip 包名 zeroconf / 项目名 python-zeroconf）：%s" % e
        return out

    seconds = float(seconds or MDNS_ENUM_TIMEOUT)
    types, inst_names = set(), {}

    class TypeSpy(ServiceListener):
        # 关键：浏览 `_services._dns-sd._udp.local.` 时，回调的 type_ 参数是**元类型本身**，
        # 真正的服务类型在 name 里（实测本机广播回条：add '_services._dns-sd._udp.local.' '_teamviewer._tcp.local.'）。
        # 上一版我 types.add(type_)，结果把元类型当服务类型再拿去浏览/查询，抛 BadTypeInNameException，
        # 被 except 吞掉后报 backend=unavailable —— 看起来像"网段里没有设备"，其实是代码错。
        def add_service(self, zc, type_, name):
            types.add(name)

        def remove_service(self, zc, type_, name):
            pass

        def update_service(self, zc, type_, name):
            pass

    class InstSpy(ServiceListener):
        def add_service(self, zc, type_, name):
            inst_names.setdefault(type_, set()).add(name)

        def remove_service(self, zc, type_, name):
            pass

        def update_service(self, zc, type_, name):
            pass

    zc = Zeroconf()
    browsers = []
    try:
        tl = TypeSpy()
        browsers.append(ServiceBrowser(zc, "_services._dns-sd._udp.local.", tl))
        time.sleep(max(1.0, seconds))
        # 再逐类型浏览实例（只列现场广播出来的，不猜）
        for t in sorted(types):
            spy = InstSpy()
            browsers.append(ServiceBrowser(zc, t, spy))
        if types:
            time.sleep(max(1.0, seconds))
        for t, names in inst_names.items():
            for nm in sorted(names):
                info = zc.get_service_info(t, nm)
                if info is None:
                    out["instances"].append({"type": t, "name": nm, "server": "",
                                             "port": None, "address": "", "properties": {},
                                             "note": "查询无应答"})
                    continue
                addrs = getattr(info, "addresses", None) or []
                ip = ""
                try:
                    if addrs:
                        ip = socket.inet_ntoa(addrs[0])
                except Exception:
                    ip = str(addrs[0]) if addrs else ""
                props = {}
                for k, v in (getattr(info, "properties", None) or {}).items():
                    kk = k.decode() if isinstance(k, bytes) else str(k)
                    vv = v.decode(errors="replace") if isinstance(v, bytes) else str(v)
                    # 凭据类键一律打码：实测本机 mDNS 枚举把第三方服务的 Token 原样带出来了，
                    # 这类值一旦进日志或交付文档就是外泄。键名命中即掩，不判断值像不像。
                    if re.search(r"(?i)(token|password|passwd|secret|key|auth|session|cookie)", kk):
                        vv = "***masked***"
                    props[kk] = vv
                out["instances"].append({
                    "type": t, "name": nm, "server": str(getattr(info, "server", "") or ""),
                    "port": getattr(info, "port", None), "address": ip, "properties": props})
        out["types"] = sorted(types)
        out["backend"] = "zeroconf"
    except Exception as e:
        out["note"] = "mDNS 枚举异常：%s: %s" % (type(e).__name__, str(e)[:120])
    finally:
        for br in browsers:
            try:
                br.cancel()
            except Exception:
                pass
        try:
            zc.close()
        except Exception:
            pass
    return out


# ---------- main discovery ----------

def discover_host(ip, timeout=1, max_concurrent=32):
    """Discover a single host: ping, ARP, banner, mDNS."""
    result = {
        "ip": str(ip),
        "mac": None,
        "oui": None,
        "hostname": "",
        "open_ports": [],
        "mdns_name": "",
        "type": "未扫描",
    }

    # 1. Ping sweep —— alive 必须写进结果：api_collect 的过滤条件读的就是这个键，
    #    旧代码从不设置它，所以"活着但端口没横幅"的设备整台消失（12-07 实测 hosts=[] 就是这个）
    if not ping_host(ip, timeout):
        result["alive"] = False
        return result
    result["alive"] = True

    # 2. ARP lookup for MAC
    mac = arp_lookup(ip)
    result["mac"] = mac
    if mac:
        result["oui"] = extract_oui(mac)

    # 3. TCP banner grab on common ports
    # 502 是 Modbus TCP 标准口；5020/5021 是网关与调试常用替代口。
    # 旧清单里的 50200 是 5020 的笔误（打错一个 0），已换成真实存在的端口。
    common_ports = [80, 443, 22, 502, 503, 5020, 5021, 8080, 8899, 9000, 3232, 5432]
    open_ports = []
    # 旧的手写 mdns_query(ip) 调用已删除：它把点分域名当 qname 发（DNS 要"长度字节+标签"编码），
    # 实测恒返回空串，却每台白等 1 秒。真正的 mDNS 枚举在下面 mdns_enumerate()（zeroconf 后端），
    # 由 /api/collect/scan 在网段级别做一次并回填到各行，比逐台问更准也更快。

    # 串行探 12 个端口 = 死主机也要 12 秒；改成并发一批，端口超时压到 0.6s
    pto = min(timeout, 0.6)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(common_ports)) as pp:
        probes = list(pp.map(lambda pt: (pt,) + tcp_probe(ip, pt, pto), common_ports))
    for port, is_open, banner in probes:
        if is_open:
            open_ports.append(port)
            # 横幅只用来顺手取主机名；没有横幅不代表端口没开
            if not result["hostname"] and ("host" in banner.lower() or "server" in banner.lower()):
                result["hostname"] = banner.split("\n")[0][:32]

    result["open_ports"] = sorted(open_ports)

    # 4. Classify
    result["type"] = classify_device(ip, open_ports, result["mdns_name"])

    return result

def main():
    parser = argparse.ArgumentParser(
        description="LAN device discovery (read-only, /24 subnet only)"
    )
    parser.add_argument(
        "--subnet",
        default="<服务器IP>/24",
        help="CIDR subnet to scan (default: <服务器IP>/24)",
    )
    parser.add_argument(
        "--timeout", type=float, default=1, help="Per-address timeout in seconds (default: 1)"
    )
    parser.add_argument(
        "--max-concurrent",
        type=int,
        default=32,
        help="Max concurrent probes (default: 32, per ticket constraint)",
    )
    args = parser.parse_args()

    net, broadcast, hosts = parse_subnet(args.subnet)
    local_ip = get_local_ip()
    print(f"Local IP: {local_ip}")
    print(f"Scaning subnet: {net} ({hosts.__len__()} hosts)")
    print(f"Timeout: {args.timeout}s, Max concurrent: {args.max_concurrent}")
    print("-" * 60)

    # Discover hosts concurrently
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.max_concurrent) as executor:
        futures = {executor.submit(discover_host, ip, args.timeout): ip for ip in hosts}
        for future in concurrent.futures.as_completed(futures):
            try:
                r = future.result()
                if r["mac"] or r["open_ports"]:  # only record discovered hosts
                    results.append(r)
            except Exception as e:
                print(f"Error scanning: {e}")

    # Sort by IP
    results.sort(key=lambda r: ipaddress.ip_address(r["ip"]))

    # Output CSV
    output_file = f"lan_discovery_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    fieldnames = [
        "IP", "MAC", "OUI", "主机名", "开放端口", "疑似类型"
    ]
    with open(output_file, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow({
                "IP": r["ip"],
                "MAC": r["mac"] or "",
                "OUI": r["oui"] or "",
                "主机名": r["hostname"][:32] if r["hostname"] else "",
                "开放端口": ",".join(map(str, r["open_ports"])) if r["open_ports"] else "",
                "疑似类型": r["type"],
            })

    print(f"\nDiscovery complete: {len(results)} devices found")
    print(f"Output written to: {output_file}")

    # Print summary
    for r in results[:20]:  # first 20 lines
        ports_str = ",".join(map(str, r["open_ports"])) if r["open_ports"] else "(-)"
        print(f"  {r['ip']:15} | MAC:{r['mac'] or '':17} | OUI:{r['oui'] or '':8} | Type:{r['type']:30} | Ports:{ports_str}")

    if len(results) > 20:
        print(f"  ... and {len(results) - 20} more devices")

    # Device count summary
    types = defaultdict(int)
    for r in results:
        types[r["type"]] += 1
    print("\nDevice type summary:")
    for t, c in sorted(types.items(), key=lambda x: -x[1]):
        print(f"  {t}: {c}")

    return output_file

if __name__ == "__main__":
    main()