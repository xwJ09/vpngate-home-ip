#!/usr/bin/env python3
"""Regenerate JP/KR residential pool + Clash Verge extension script.

Jie approved running erick-hj010/vpngate-auto-sub's build_clash.py weekly
(2026-12-13). Direct vpngate.net fetch is blocked from this egress, so the
list comes from the GeorgeXie2333/vpngate-list-mirror jsDelivr CSV.
public-vpn (university relay) rows are filtered out: they are not
residential and are heavily risk-flagged.
The provider-based standalone config failed in Jie's Clash Verge Rev because
the airport provider fetched no nodes. Current Verge Rev extension-overwrite
YAML also ignores prepend-*/append-* directives, so output is a per-profile
extension script (JavaScript main(config)) for his existing airport profile.
The script builds its own flat front group from concrete airport proxies at
runtime: referencing the airport main selector by its displayed name failed
validation on 2026-12-13 (dialer-proxy not found). Japan/Korea residential groups are manual select groups ordered score-first
(defaulting to the highest-score node), not url-test: on 2026-12-13 url-test
left the selection on a dead first node while only JP-03 was alive and Jie
lost connectivity; fallback country groups then proved impossible for Jie to
select manually, so country choice is manual while 家宽出口/总出口 remain
fallback for country/front failover. DNS goes via the front group so a dead residential pool cannot
take DNS down with it. An 出口模式 select group defaults to 总出口
(residential) and can be switched in the proxy page to 日本家宽 or
韩国家宽 (manual residential node choice), 美国站点 (airport US nodes, no
residential hop), or 家宽前置. Jie's subscription link is never
stored here.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import date

BASE = os.path.dirname(os.path.abspath(__file__))
CSV_URL = "https://cdn.jsdelivr.net/gh/GeorgeXie2333/vpngate-list-mirror@latest/data/vpngate.csv"
INDEX_URL = "https://raw.githubusercontent.com/GeorgeXie2333/vpngate-list-mirror/main/latest.json"
AIRPORT_GROUP = "YOUR_AIRPORT_GROUP"
FRONT_GROUP = "家宽前置"


def main():
    fetched_at = "unknown"
    try:
        with urllib.request.urlopen(INDEX_URL, timeout=30) as r:
            fetched_at = json.load(r).get("fetched_at", "unknown")
    except Exception as e:
        print(f"WARN index fetch failed: {e}", file=sys.stderr)

    csv_path = os.path.join(BASE, "vpngate.csv")
    req = urllib.request.Request(CSV_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    if len(data) < 100_000 or b"*vpn_servers" not in data[:100]:
        print("ERROR mirror CSV looks wrong, aborting, old config kept", file=sys.stderr)
        return 1
    with open(csv_path, "wb") as f:
        f.write(data)
    nopub = os.path.join(BASE, "vpngate-nopub.csv")
    with open(csv_path, encoding="utf-8", errors="replace") as f, open(nopub, "w") as out:
        for line in f:
            if not line.startswith("public-vpn-"):
                out.write(line)

    pool = os.path.join(BASE, "vpngate-jp-kr.yaml")
    env = dict(os.environ, VPNGATE_IP_CHECK_BUDGET="120")
    r = subprocess.run(
        [sys.executable, os.path.join(BASE, "repo/scripts/build_clash.py"),
         "--country", "JP,KR", "--tcp-only", "--csv", nopub, "--out", pool],
        capture_output=True, text=True, env=env, timeout=300)
    print(r.stdout.strip())
    if r.returncode != 0:
        print("ERROR build_clash failed:\n" + r.stderr[-2000:], file=sys.stderr)
        return 1
    nodes = []
    m = re.search(r"\[(\{.*\})\]\s*$", r.stderr.strip(), re.S)
    if m:
        nodes = json.loads("[" + m.group(1) + "]")

    try:
        import yaml
    except ImportError:
        print("ERROR PyYAML is required to build the extension script", file=sys.stderr)
        return 1
    with open(pool, encoding="utf-8") as f:
        pool_doc = yaml.safe_load(f) or {}
    proxies = pool_doc.get("proxies") or []
    for proxy in proxies:
        proxy["dialer-proxy"] = FRONT_GROUP
    names = [proxy["name"] for proxy in proxies]
    jp = [n for n in names if n.startswith("JP-")]
    kr = [n for n in names if n.startswith("KR-")]
    if len(jp) < 3 or len(kr) < 3:
        print(f"ERROR pool too thin jp={len(jp)} kr={len(kr)}, old config kept", file=sys.stderr)
        return 1
    # Fallback groups try members in order, so put the highest-score
    # volunteer nodes first instead of build_clash.py's clean-first order.
    score_by_name = {n.get("name"): n.get("score", 0) for n in nodes}
    if score_by_name:
        proxies.sort(key=lambda proxy: (
            0 if proxy["name"].startswith("JP-") else 1,
            -score_by_name.get(proxy["name"], 0)))
        names = [proxy["name"] for proxy in proxies]
        jp = [n for n in names if n.startswith("JP-")]
        kr = [n for n in names if n.startswith("KR-")]

    def grp(name, typ, members, interval=120, timeout=10000):
        if typ == "select":
            return {"name": name, "type": typ, "proxies": members}
        return {
            "name": name,
            "type": typ,
            "url": "https://1.1.1.1/cdn-cgi/trace",
            "expected-status": 200,
            "interval": interval,
            "timeout": timeout,
            "max-failed-times": 1,
            "lazy": False,
            "proxies": members,
        }

    groups = [
        grp("日本家宽", "select", jp),
        grp("韩国家宽", "select", kr),
        grp("家宽出口", "fallback", ["日本家宽", "韩国家宽"], interval=60),
        grp("总出口", "fallback", ["家宽出口", FRONT_GROUP, "REJECT"], interval=60),
    ]
    rules = [
        "IP-CIDR,127.0.0.0/8,DIRECT,no-resolve",
        "IP-CIDR,10.0.0.0/8,DIRECT,no-resolve",
        "IP-CIDR,172.16.0.0/12,DIRECT,no-resolve",
        "IP-CIDR,192.168.0.0/16,DIRECT,no-resolve",
        "GEOIP,CN,DIRECT",
        "MATCH,出口模式",
    ]
    dns = {
        "enable": True,
        "ipv6": False,
        "enhanced-mode": "fake-ip",
        "fake-ip-range": "198.18.0.1/16",
        "nameserver": [
            "https://8.8.8.8/dns-query#家宽前置",
            "https://1.1.1.1/dns-query#家宽前置",
        ],
        "proxy-server-nameserver": ["223.5.5.5", "8.8.8.8"],
        "default-nameserver": ["223.5.5.5"],
    }
    assert len(proxies) == len(names)
    assert all(proxy.get("dialer-proxy") == FRONT_GROUP for proxy in proxies)
    assert [group["name"] for group in groups] == [
        "日本家宽", "韩国家宽", "家宽出口", "总出口"]
    assert groups[-1]["proxies"] == ["家宽出口", FRONT_GROUP, "REJECT"]

    script = """// Clash Verge Rev 订阅扩展脚本：日韩家宽出口（__DATE__ 生成，节点池半衰期约 1-2 周）
// 用法：订阅页右键「__AIRPORT_GROUP__」-> 扩展脚本 -> 整段粘贴并保存。
// 不要粘到扩展覆写配置：新版 Verge Rev 已不处理 prepend-*/append-* YAML 指令。
// 前置由脚本运行时从机场具体节点里自建「家宽前置」fallback 组，不引用机场主组名。
// 日本/韩国家宽组可手动选节点（默认分数最高）；DNS 走家宽前置，家宽全灭也不断 DNS。
// 效果：私网与国内流量直连，其余走 出口模式（默认总出口=日韩家宽优先；可在代理页切美国站点或家宽前置）。
// 纪律：重要账号/密码/支付永不走这条线；注册登录手动钉一个家宽节点全程不换。
const RESIDENTIAL_PROXIES = __PROXIES__;
const RESIDENTIAL_GROUPS = __GROUPS__;
const PREPEND_RULES = __RULES__;
const DNS_CONFIG = __DNS__;
const FRONT_GROUP_NAME = "__FRONT_GROUP__";
const MODE_GROUP_NAME = "出口模式";
const US_GROUP_NAME = "美国站点";
const US_WORDS = ["美国", "United States", "USA"];
const AIRPORT_GROUP_HINT = "__AIRPORT_GROUP__";
const INFO_WORDS = ["状态", "余额", "官网", "欠费", "流量", "到期", "过期", "订阅", "重置"];
const PREFERRED_FRONT_WORDS = ["日本", "韩国", "新加坡", "香港", "台湾", "泰国"];

function containsAny(text, words) {
  for (let i = 0; i < words.length; i++) {
    if (text.indexOf(words[i]) !== -1) return true;
  }
  return false;
}

function copyObject(source) {
  const copy = {};
  for (const key in source) copy[key] = source[key];
  return copy;
}

function main(config) {
  config.proxies = config.proxies || [];
  config["proxy-groups"] = config["proxy-groups"] || [];
  config.rules = config.rules || [];

  const proxyNames = RESIDENTIAL_PROXIES.map(function (proxy) { return proxy.name; });
  const groupNames = RESIDENTIAL_GROUPS.map(function (group) { return group.name; });
  groupNames.push(FRONT_GROUP_NAME);
  groupNames.push(MODE_GROUP_NAME);
  groupNames.push(US_GROUP_NAME);

  const existingProxies = config.proxies.filter(function (proxy) {
    return proxyNames.indexOf(proxy.name) === -1;
  });
  const existingGroups = config["proxy-groups"].filter(function (group) {
    return groupNames.indexOf(group.name) === -1;
  });

  const airportProxyNames = existingProxies
    .map(function (proxy) { return proxy.name; })
    .filter(function (name) { return !containsAny(name, INFO_WORDS); });
  const preferredFrontNames = airportProxyNames.filter(function (name) {
    return containsAny(name, PREFERRED_FRONT_WORDS);
  });
  const frontCandidates = preferredFrontNames.length >= 3
    ? preferredFrontNames
    : airportProxyNames;
  function frontPriority(name) {
    if (name.indexOf("日本") !== -1 && name.indexOf("Pro") !== -1) return 0;
    if (name.indexOf("新加坡") !== -1 && name.indexOf("Pro") !== -1) return 1;
    if (name.indexOf("台湾") !== -1) return 2;
    if (name.indexOf("香港") !== -1) return 3;
    if (name.indexOf("日本") !== -1) return 4;
    if (name.indexOf("新加坡") !== -1) return 5;
    if (name.indexOf("韩国") !== -1) return 6;
    if (name.indexOf("泰国") !== -1) return 7;
    return 8;
  }
  const frontMembers = frontCandidates
    .map(function (name, index) { return { name: name, index: index }; })
    .sort(function (a, b) {
      const diff = frontPriority(a.name) - frontPriority(b.name);
      return diff !== 0 ? diff : a.index - b.index;
    })
    .map(function (item) { return item.name; });

  let frontName = FRONT_GROUP_NAME;
  let frontGroup = null;
  if (frontMembers.length > 0) {
    frontGroup = {
      name: FRONT_GROUP_NAME,
      type: "fallback",
      url: "https://1.1.1.1/cdn-cgi/trace",
      "expected-status": 200,
      interval: 60,
      timeout: 5000,
      "max-failed-times": 1,
      lazy: false,
      proxies: frontMembers
    };
  } else {
    // Airport nodes may live only in proxy-providers; fall back to an
    // existing group, using its exact runtime name rather than a guess.
    let fallbackGroup = null;
    for (let i = 0; i < existingGroups.length; i++) {
      const name = existingGroups[i].name || "";
      if (name === AIRPORT_GROUP_HINT || name.indexOf(AIRPORT_GROUP_HINT) !== -1) {
        fallbackGroup = existingGroups[i];
        break;
      }
      if (!fallbackGroup && name === "自动选择") fallbackGroup = existingGroups[i];
    }
    if (!fallbackGroup && existingGroups.length > 0) fallbackGroup = existingGroups[0];
    if (!fallbackGroup) return config;
    frontName = fallbackGroup.name;
  }

  const residentialProxies = RESIDENTIAL_PROXIES.map(function (proxy) {
    const copy = copyObject(proxy);
    copy["dialer-proxy"] = frontName;
    return copy;
  });
  const residentialGroups = RESIDENTIAL_GROUPS.map(function (group) {
    const copy = copyObject(group);
    if (copy.name === "总出口") copy.proxies = ["家宽出口", frontName, "REJECT"];
    return copy;
  });

  const usMembers = airportProxyNames.filter(function (name) {
    return containsAny(name, US_WORDS);
  });
  const usGroup = usMembers.length > 0
    ? { name: US_GROUP_NAME, type: "select", proxies: usMembers }
    : null;
  const modeMembers = ["总出口", "日本家宽", "韩国家宽"]
    .concat(usGroup ? [US_GROUP_NAME] : [])
    .concat([frontName]);
  const modeGroup = { name: MODE_GROUP_NAME, type: "select", proxies: modeMembers };

  config.proxies = residentialProxies.concat(existingProxies);
  config["proxy-groups"] = existingGroups
    .concat([modeGroup])
    .concat(frontGroup ? [frontGroup] : [])
    .concat(residentialGroups)
    .concat(usGroup ? [usGroup] : []);
  config.rules = PREPEND_RULES.concat(config.rules.filter(function (rule) {
    return PREPEND_RULES.indexOf(rule) === -1;
  }));
  const dnsConfig = copyObject(DNS_CONFIG);
  dnsConfig.nameserver = [
    "https://8.8.8.8/dns-query#" + frontName,
    "https://1.1.1.1/dns-query#" + frontName
  ];
  config.dns = dnsConfig;
  return config;
}
"""
    script = (script
              .replace("__DATE__", date.today().isoformat())
              .replace("__AIRPORT_GROUP__", AIRPORT_GROUP)
              .replace("__FRONT_GROUP__", FRONT_GROUP)
              .replace("__PROXIES__", json.dumps(proxies, ensure_ascii=False, indent=2))
              .replace("__GROUPS__", json.dumps(groups, ensure_ascii=False, indent=2))
              .replace("__RULES__", json.dumps(rules, ensure_ascii=False, indent=2))
              .replace("__DNS__", json.dumps(dns, ensure_ascii=False, indent=2)))
    out_path = os.path.join(BASE, "vpngate-verge-extension-script.js")
    tmp = out_path + ".tmp.js"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(script)
    import shutil
    node_bin = shutil.which("node")
    if node_bin:
        check = subprocess.run([node_bin, "--check", tmp],
                               capture_output=True, text=True, timeout=30)
        if check.returncode != 0:
            os.unlink(tmp)
            print("ERROR generated extension script failed node --check:\n"
                  + check.stderr[-2000:], file=sys.stderr)
            return 1
    os.replace(tmp, out_path)

    # ISP summary for the report
    summary = {"mirror_fetched_at": fetched_at, "jp": len(jp), "kr": len(kr),
               "out": out_path, "nodes": []}
    if nodes:
        try:
            ips = [n["ip"] for n in nodes]
            req = urllib.request.Request(
                "http://ip-api.com/batch?fields=query,isp,proxy,hosting",
                data=json.dumps(ips).encode(),
                headers={"Content-Type": "application/json"})
            info = {x["query"]: x for x in json.load(urllib.request.urlopen(req, timeout=20))}
            for n in nodes:
                i = info.get(n["ip"], {})
                summary["nodes"].append({
                    "name": n["name"], "ip": n["ip"], "speed_mbps": n["speed_mbps"],
                    "isp": i.get("isp"), "proxy": i.get("proxy"), "hosting": i.get("hosting")})
        except Exception as e:
            summary["isp_check_error"] = str(e)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
