import json
import os
import time
from datetime import datetime, timedelta
import pytest
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys


@pytest.fixture( scope="function" )
def driver():
    # 提交最终代码脚本时，请将驱动路径换回官方路径"C:\\Program Files\\Google\\Chrome\\Application\\chromedriver.exe"
    service = Service(
        executable_path="C:\\Program Files\\Google\\Chrome\\Application\\chromedriver.exe" )
    options = webdriver.ChromeOptions()
    options.add_argument("--disable-blink-features=AutomationControlled")
    driver = webdriver.Chrome(service=service, options=options)
    driver.get( "https://www.sf-express.com/" )
    driver.maximize_window()
    driver.implicitly_wait( 10 )
    yield driver
    driver.quit()


class TestSF:

    # test-code-start

    BASE = "https://www.sf-express.com"
    # 运费时效页两个带 id 的地区选择弹窗；其余页面（服务网点/收寄标准/服务范围）为匿名 .city-picker
    PICKER_ID = {"origion": "origincityPicker", "dests": "destsCityPicker"}
    # 各功能页地址
    PAGE_URL = {
        "运费时效": "/chn/sc/price-query",
        "服务网点": "/chn/sc/outlets-query",
        "收寄标准": "/chn/sc/accept-query",
        "服务范围": "/chn/sc/range-query",
    }
    RECORD_FILE = "case_results.jsonl"

    # ==================== 基础工具 ====================

    @staticmethod
    def _norm(text):
        """压缩空白，便于文本比对。"""
        return " ".join((text or "").split())

    def _record(self, case_id, actual):
        """记录实际结果，供测试用例表回填。"""
        try:
            with open(self.RECORD_FILE, "a", encoding="utf-8") as fp:
                fp.write(json.dumps({"case": case_id, "actual": actual}, ensure_ascii=False) + "\n")
        except Exception:
            pass
        print("[%s] %s" % (case_id, actual))

    def _handle_cookie(self, driver):
        """关闭 Cookies 使用策略弹窗。"""
        try:
            for btn in driver.find_elements(By.XPATH, "//*[normalize-space(text())='同意']"):
                if btn.is_displayed():
                    driver.execute_script("arguments[0].click()", btn)
                    time.sleep(1)
                    return True
        except Exception:
            pass
        return False

    def _open_page(self, driver, menu_name):
        """按说明书流程：首页 → 服务支持 → 左侧菜单进入目标功能页。"""
        try:
            driver.get(self.BASE + "/chn/sc/support")
            time.sleep(4)
            self._handle_cookie(driver)
            for item in driver.find_elements(By.CSS_SELECTOR, ".side-child-item"):
                if self._norm(item.text) == menu_name:
                    driver.execute_script("arguments[0].click()", item)
                    time.sleep(4)
                    break
        except Exception:
            pass
        target = self.PAGE_URL[menu_name]
        if target not in driver.current_url:
            driver.get(self.BASE + target)
            time.sleep(5)
            self._handle_cookie(driver)
            self._handle_cookie(driver)
        return driver

    ACTIVE_PICKER = "__activeCityPicker__"

    def _tag_active_picker(self, driver):
        """给当前可见的地区弹窗打上临时 id 并返回，便于精确定位弹窗内部元素。"""
        return driver.execute_script(
            "const a=[...document.querySelectorAll('.city-picker')]"
            ".filter(e=>e.getBoundingClientRect().height>100);"
            "if(!a.length)return null;"
            "const p=a[a.length-1];"
            "if(!p.id)p.id=arguments[0];"
            "return p.id;", self.ACTIVE_PICKER)

    def _open_city_picker(self, driver, trigger_selector):
        """点击地区选择框，返回当前可见弹窗的 id。"""
        driver.execute_script(
            "arguments[0].click()", driver.find_element(By.CSS_SELECTOR, trigger_selector))
        for _ in range(24):
            time.sleep(0.5)
            pid = self._tag_active_picker(driver)
            if pid:
                return pid
        return None

    def _select_city(self, driver, pid, keyword, full_name, match="exact", tab=None):
        """在地区弹窗中输入关键字并选中目标地区。"""
        base = ("#%s " % pid) if pid else ""
        if tab:
            try:
                for t in driver.find_elements(By.CSS_SELECTOR, base + "ul.tab-inner li.tab-item"):
                    if t.is_displayed() and self._norm(t.text) == tab:
                        driver.execute_script("arguments[0].click()", t)
                        time.sleep(1.5)
                        break
            except Exception:
                pass
        box = driver.find_element(By.CSS_SELECTOR, base + "input.city-search")
        box.click()
        box.clear()
        box.send_keys(keyword)
        for _ in range(30):
            time.sleep(0.5)
            for item in driver.find_elements(By.CSS_SELECTOR, base + "div.address-name"):
                if not item.is_displayed():
                    continue
                text = self._norm(item.text)
                hit = (text == full_name) if match == "exact" else text.endswith(full_name)
                if hit:
                    driver.execute_script("arguments[0].click()", item)
                    time.sleep(1.5)
                    return text
        return None

    def _pick_region(self, driver, figure_id, keyword, full_name, match="exact", tab=None):
        """运费时效页：选择始发地或目的地（触发元素为 figure#origion/.item-city）。"""
        pid = self._open_city_picker(driver, "figure#%s .item-city" % figure_id)
        if pid is None:
            pid = self.PICKER_ID.get(figure_id)
        return self._select_city(driver, pid, keyword, full_name, match=match, tab=tab)

    def _pick_region_by_input(self, driver, placeholder_part, keyword, full_name,
                              match="exact", tab=None):
        """收寄标准页：按输入框 placeholder 定位始发地/目的地，再在匿名弹窗中选地区。"""
        trigger = None
        for el in driver.find_elements(By.CSS_SELECTOR, "input"):
            try:
                if el.rect["width"] > 1 and placeholder_part in (el.get_attribute("placeholder") or ""):
                    trigger = el
                    break
            except Exception:
                continue
        if trigger is None:
            return None
        driver.execute_script("arguments[0].click()", trigger)
        pid = None
        for _ in range(24):
            time.sleep(0.5)
            pid = self._tag_active_picker(driver)
            if pid:
                break
        return self._select_city(driver, pid, keyword, full_name, match=match, tab=tab)

    def _fill_detail_address(self, driver, figure_id, keyword):
        """填写详细地址：直接输入需求文档给定的地址文本（等待联想框出现后收起）。"""
        el = driver.find_element(By.CSS_SELECTOR, "figure#%s .address-detailed input" % figure_id)
        driver.execute_script("arguments[0].removeAttribute('disabled')", el)
        driver.execute_script("arguments[0].focus()", el)
        el.clear()
        el.send_keys(keyword)
        appeared = False
        for _ in range(12):
            time.sleep(0.5)
            for item in driver.find_elements(By.CSS_SELECTOR, "figure#%s li.add-ass-item" % figure_id):
                if item.is_displayed() and self._norm(item.text).startswith(keyword):
                    appeared = True
                    break
            if appeared:
                break
        try:
            driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
        except Exception:
            pass
        time.sleep(0.6)
        return el.get_attribute("value")

    def _set_weight_volume(self, driver, weight, volume):
        """填写重量与体积（volume 为 None 表示体积不填写）。"""
        box = driver.find_element(By.CSS_SELECTOR, ".weight input")
        box.clear()
        if weight is not None:
            box.send_keys(str(weight))
        if volume:
            for el, val in zip(driver.find_elements(By.CSS_SELECTOR, ".query-volume input"), volume):
                el.clear()
                if val not in (None, ""):
                    el.send_keys(str(val))

    def _open_time_panel(self, driver):
        ActionChains(driver).move_to_element(
            driver.find_element(By.CSS_SELECTOR, "#datetime .el-date-editor")).click().perform()
        for _ in range(20):
            time.sleep(0.5)
            if driver.execute_script("return !!document.querySelector('.el-picker-panel')"):
                return True
        return False

    def _click_panel_button(self, driver, label):
        for btn in driver.find_elements(By.CSS_SELECTOR, ".el-picker-panel__footer button"):
            if self._norm(btn.text) == label:
                driver.execute_script("arguments[0].click()", btn)
                time.sleep(1.5)
                return True
        return False

    def _set_panel_date(self, driver, target_date):
        """在日期面板中点击目标日期（同月内）。"""
        for cell in driver.find_elements(
                By.CSS_SELECTOR,
                ".el-picker-panel td.available:not(.prev-month):not(.next-month) span"):
            if self._norm(cell.text) == str(target_date.day):
                driver.execute_script("arguments[0].click()", cell)
                time.sleep(1)
                return True
        return False

    def _set_panel_time(self, driver, time_text):
        """在日期面板的“选择时间”输入框中填写时间。"""
        try:
            el = driver.find_element(
                By.CSS_SELECTOR, '.el-date-picker__time-header input[placeholder="选择时间"]')
            el.click()
            el.send_keys(Keys.CONTROL, "a")
            el.send_keys(Keys.DELETE)
            el.send_keys(time_text)
            time.sleep(0.5)
            el.send_keys(Keys.ENTER)
            time.sleep(1)
            return True
        except Exception:
            try:
                driver.execute_script(
                    "const i=document.querySelector('.el-date-picker__time-header "
                    "input[placeholder=\"选择时间\"]');i.value=arguments[0];"
                    "i.dispatchEvent(new Event('input',{bubbles:true}));"
                    "i.dispatchEvent(new Event('change',{bubbles:true}));"
                    "i.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));",
                    time_text)
                time.sleep(1)
                return True
            except Exception:
                return False

    def _set_send_time(self, driver, mode="today", time_text=None):
        """寄件时间：mode = today / now / 数字（天数偏移）。"""
        if not self._open_time_panel(driver):
            return None
        if mode == "now":
            self._click_panel_button(driver, "此刻")
        elif mode == "today":
            self._set_panel_date(driver, datetime.now())
        elif isinstance(mode, int):
            self._set_panel_date(driver, datetime.now() + timedelta(days=mode))
        if time_text:
            self._set_panel_time(driver, time_text)
        self._click_panel_button(driver, "确定")
        time.sleep(1)
        try:
            return self._norm(driver.find_element(By.CSS_SELECTOR, "figure#datetime").text)
        except Exception:
            return None

    def _click_query(self, driver, selector="button.search"):
        """等待查询按钮可用后点击（必填项未填完时按钮带 disabled）。"""
        btn = None
        for _ in range(40):
            btn = driver.find_element(By.CSS_SELECTOR, selector)
            if "disabled" not in (btn.get_attribute("class") or ""):
                break
            time.sleep(0.5)
        driver.execute_script("arguments[0].click()", btn)
        time.sleep(8)

    def _result_text(self, driver, limit=700):
        """提取运费时效查询结果区域文本：优先取“快递产品”结果区，否则截去页脚取内容区末段。"""
        try:
            return driver.execute_script(
                "let b=document.body.innerText||'';"
                "const i=b.indexOf('快递产品');"
                "if(i>=0){return b.slice(i, i+arguments[0]);}"
                "const j=b.indexOf('SF EXPRESS');"
                "if(j>0){b=b.slice(0,j);}"
                "b=b.replace(/[\\s\\u00a0]+$/,'');"
                "return b.length>arguments[0] ? b.slice(-arguments[0]) : b;", limit)
        except Exception:
            return ""

    def _result_box_text(self, driver, limit=800, wait=18):
        """提取收寄标准/服务范围查询结果容器（div.result-box）的文本，结果未渲染时轮询等待。"""
        text = ""
        for _ in range(max(1, int(wait / 1.5))):
            try:
                text = driver.execute_script(
                    "const b=document.querySelector('.result-box');"
                    "return b ? (b.innerText||'') : '';")
            except Exception:
                text = ""
            text = self._norm(text).replace(" ", "")
            if len(text) > 12:
                break
            time.sleep(1.5)
        return text[:limit]

    def _click_result_tab(self, driver, tab_name):
        """点击查询结果区的产品页签：快递产品 / 大件（20kg+）/ 冷运。"""
        for el in driver.find_elements(By.CSS_SELECTOR, "li"):
            if el.is_displayed() and self._norm(el.text) == tab_name:
                driver.execute_script("arguments[0].click()", el)
                time.sleep(4)
                return True
        return False

    def _click_other_service(self, driver, service_name):
        """点击运费时效页“其他服务”中的条目（结构：div.other-services > a.other-service，标题在 span）。"""
        handles = set(driver.window_handles)
        for el in driver.find_elements(By.CSS_SELECTOR, "div.other-services a.other-service"):
            if not el.is_displayed():
                continue
            title = ""
            try:
                title = self._norm(el.find_element(By.CSS_SELECTOR, ".service-title span").text)
            except Exception:
                title = self._norm(el.text)[:4]
            if title != service_name:
                continue
            href = el.get_attribute("href")
            driver.execute_script("arguments[0].click()", el)
            time.sleep(4)
            new = set(driver.window_handles) - handles
            if new:
                driver.switch_to.window(new.pop())
                time.sleep(3)
            elif href:
                # 未打开新标签页（被拦截）时直接跳转
                driver.get(href)
                time.sleep(4)
            return True
        return False

    def _close_all_extra_tabs(self, driver):
        """关闭除第一个以外的所有标签页，并切回第一个。"""
        try:
            main = driver.window_handles[0]
            for handle in driver.window_handles[1:]:
                driver.switch_to.window(handle)
                driver.close()
            driver.switch_to.window(main)
        except Exception:
            pass

    def _close_extra_tab(self, driver, main_handle):
        """关闭其他服务打开的标签页并回到主标签页。"""
        try:
            if driver.current_window_handle != main_handle:
                driver.close()
                driver.switch_to.window(main_handle)
                time.sleep(1)
            elif main_handle in driver.window_handles:
                driver.switch_to.window(main_handle)
        except Exception:
            pass

    def _dismiss_picker(self, driver):
        """关闭可能残留的地区弹窗，避免遮挡或干扰后续输入。"""
        try:
            driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
        except Exception:
            pass
        for _ in range(10):
            try:
                if not driver.execute_script(
                        "return [...document.querySelectorAll('.city-picker')]"
                        ".some(e=>e.getBoundingClientRect().height>100)"):
                    return True
            except Exception:
                return True
            time.sleep(0.5)
        return False

    def _set_outlets_keyword(self, driver, keyword, region_hint=None):
        """服务网点页：输入关键词并从联想列表中选择。

        页面在选定区域后会重渲染，可能把刚输入的关键词清空，因此对输入框内容做校验并重试；
        联想列表可能返回跨区域的同名地点（如“天虹商场”有 10 条，多数不在已选行政区），
        因此当给出 region_hint 时优先选择地址中包含该行政区的候选。
        """
        self._dismiss_picker(driver)
        time.sleep(1)
        for _ in range(4):
            box = None
            for el in driver.find_elements(By.CSS_SELECTOR, "input.keyWord"):
                try:
                    if el.is_displayed():
                        box = el
                        break
                except Exception:
                    continue
            if box is None:
                time.sleep(2)
                continue
            driver.execute_script("arguments[0].click()", box)
            box.clear()
            box.send_keys(keyword)
            time.sleep(2)
            if keyword not in (box.get_attribute("value") or ""):
                time.sleep(2)
                continue
            for _ in range(24):
                time.sleep(0.5)
                cands = []
                for item in driver.find_elements(By.CSS_SELECTOR, ".key-word-query ul li"):
                    if not item.is_displayed() or "无相关地址" in item.text:
                        continue
                    if keyword in item.text:
                        cands.append(item)
                if not cands:
                    continue
                target = None
                if region_hint:
                    for item in cands:
                        if region_hint in self._norm(item.text):
                            target = item
                            break
                if target is None:
                    target = cands[0]
                driver.execute_script("arguments[0].click()", target)
                time.sleep(2)
                return True
            if keyword in (box.get_attribute("value") or ""):
                # 联想列表未出现，但输入框已保留关键词，尝试回车触发后继续
                try:
                    box.send_keys(Keys.ENTER)
                    time.sleep(2)
                except Exception:
                    pass
                return True
            time.sleep(1)
        return False

    # 点击地图中第 i 个「距中心最近」的可用网点标记（按距离升序排序后取第 i 个）
    CLICK_MARKER_JS = (
        "const box=document.querySelector('.result-box');if(!box)return -1;"
        "const map=box.querySelector('.map')||box;"
        "const r=map.getBoundingClientRect();"
        "const cx=r.x+r.width/2,cy=r.y+r.height/2;"
        "const ms=[...box.querySelectorAll('.BMap_Marker')].filter(e=>{"
        "  const b=e.getBoundingClientRect();"
        "  return b.width>1&&b.height>1&&b.x>=r.x-40&&b.x<=r.right+40"
        "        &&b.y>=r.y-40&&b.y<=r.bottom+40;});"
        "if(!ms.length)return -1;"
        "ms.sort((a,b)=>{const ra=a.getBoundingClientRect(),rb=b.getBoundingClientRect();"
        "  return ((ra.x+ra.width/2-cx)**2+(ra.y+ra.height/2-cy)**2)"
        "       - ((rb.x+rb.width/2-cx)**2+(rb.y+rb.height/2-cy)**2);});"
        "const i=arguments[0];if(i>=ms.length)return -1;"
        "ms[i].scrollIntoView({block:'center'});"
        "ms[i].click();return i;")

    # 网点详情气泡文本（含网点名称、地址、距离、电话、营业时间）
    OUTLET_DETAIL_JS = (
        "const b=document.querySelector('.BMap_bubble_content');"
        "if(!b)return '';"
        "return (b.innerText||'').replace(/\\s+/g,' ').trim().slice(0,120);")

    def _outlet_detail(self, driver):
        """返回当前已展开的网点详情文本；未展开时返回空串。"""
        try:
            text = driver.execute_script(self.OUTLET_DETAIL_JS)
        except Exception:
            return ""
        return self._norm(text)

    def _click_center_marker(self, driver, tries=6, name=None):
        """点击地图网点标记展开详情（需求文档提示网点通常位于地图中央）。

        从最靠近地图中心的标记开始依次尝试；给出 name 时优先返回名称匹配的网点，
        若始终匹配不到（线上网点数据与需求文档示例不一致）则返回最后展开的网点详情。
        """
        last = ""
        for i in range(tries):
            try:
                idx = driver.execute_script(self.CLICK_MARKER_JS, i)
            except Exception:
                idx = -1
            if idx == -1:
                time.sleep(1.5)
                continue
            time.sleep(2.5)
            detail = self._outlet_detail(driver)
            if not detail:
                continue
            if not name or name in detail:
                return detail
            last = detail
        return last

    def _map_scale(self, driver):
        """读取地图右下角比例尺文本，如「200 米」「5 公里」。"""
        try:
            return self._norm(driver.execute_script(
                "const e=document.querySelector('.BMap_scaleTxt');"
                "return e ? e.innerText : '';"))
        except Exception:
            return ""

    def _hover_zoom_control(self, driver):
        """悬停到缩放控制条，使级别标签（街道/市/省/国家）显现。"""
        try:
            ActionChains(driver).move_to_element(
                driver.find_element(By.CSS_SELECTOR, ".BMap_stdMpSlider")).perform()
            time.sleep(1.5)
            return True
        except Exception:
            return False

    def _click_zoom_level(self, driver, level):
        """点击缩放控制条中的级别标签（需求文档：R006 点击【市】）。"""
        css = {"街道": ".BMap_zlSt", "市": ".BMap_zlCity",
               "省": ".BMap_zlProv", "国家": ".BMap_zlCountry"}.get(level)
        if not css:
            return False
        self._hover_zoom_control(driver)
        try:
            return bool(driver.execute_script(
                "const c=document.querySelector(arguments[0]);if(!c)return false;"
                "const r=c.getBoundingClientRect();"
                "const x=r.x+r.width/2,y=r.y+r.height/2;"
                "const mk=(t)=>new MouseEvent(t,{bubbles:true,cancelable:true,"
                "clientX:x,clientY:y,view:window,button:0,buttons:1});"
                "c.dispatchEvent(mk('mousedown'));"
                "c.dispatchEvent(mk('mouseup'));"
                "c.dispatchEvent(mk('click'));"
                "return true;", css))
        except Exception:
            return False

    def _drag_zoom_slider(self, driver, steps=3, offset=-60):
        """拖动缩放控制条滑块到最顶端（需求文档明确要求拖动，不得点击 + / -）。"""
        self._hover_zoom_control(driver)
        try:
            bar = driver.find_element(By.CSS_SELECTOR, ".BMap_stdMpSliderBar")
            chain = ActionChains(driver).move_to_element(bar).click_and_hold().pause(0.4)
            for _ in range(steps):
                chain = chain.move_by_offset(0, offset).pause(0.4)
            chain.release().perform()
            time.sleep(2)
            return True
        except Exception:
            return False

    def _pick_anon_region(self, driver, input_index, keyword, full_name, match="exact", tab=None):
        """服务网点/服务范围页：选择收寄件区域（匿名弹窗，触发元素为 input.result）。"""
        trigger = driver.find_elements(By.CSS_SELECTOR, "input.result")[input_index]
        driver.execute_script("arguments[0].click()", trigger)
        pid = None
        for _ in range(24):
            time.sleep(0.5)
            pid = self._tag_active_picker(driver)
            if pid:
                break
        return self._select_city(driver, pid, keyword, full_name, match=match, tab=tab)

    def _select_street(self, driver, name):
        """服务范围页：选择乡/镇/街道。"""
        try:
            target = driver.find_elements(By.CSS_SELECTOR, "input.result")[1]
            driver.execute_script("arguments[0].click()", target)
            time.sleep(2.5)
            for item in driver.find_elements(By.CSS_SELECTOR, "li,div"):
                if item.is_displayed() and self._norm(item.text) == name:
                    driver.execute_script("arguments[0].click()", item)
                    time.sleep(1.5)
                    return True
        except Exception:
            pass
        return False

    def _set_goods(self, driver, keyword):
        """收寄标准页：填写托寄物品并从联想列表（div.goods-name li）中选择。"""
        box = None
        for el in driver.find_elements(By.CSS_SELECTOR, "input"):
            try:
                if el.rect["width"] > 1 and "托寄物品" in (el.get_attribute("placeholder") or ""):
                    box = el
                    break
            except Exception:
                continue
        if box is None:
            return False
        driver.execute_script("arguments[0].click()", box)
        box.clear()
        box.send_keys(keyword)
        for _ in range(24):
            time.sleep(0.5)
            for item in driver.find_elements(By.CSS_SELECTOR, "div.goods-name li"):
                if not item.is_displayed():
                    continue
                try:
                    name = self._norm(item.find_element(By.CSS_SELECTOR, ".cons-name").text)
                except Exception:
                    continue
                if name and (keyword in name or name in keyword):
                    driver.execute_script("arguments[0].click()", item)
                    time.sleep(1.5)
                    return True
        return False

    def _select_identity(self, driver, label, value):
        """收寄标准页：选择寄件人/收件人身份（个人|公司）。

        结构：div.selectbar > div.input > div.wrap > div.select-id + div.options>div
        """
        try:
            for el in driver.find_elements(By.CSS_SELECTOR, "div.select-id"):
                if not el.is_displayed() or label not in self._norm(el.text):
                    continue
                driver.execute_script("arguments[0].click()", el)
                time.sleep(2)
                wrap = el.find_element(By.XPATH, "..")
                for opt in wrap.find_elements(By.CSS_SELECTOR, "div.options > div"):
                    if opt.is_displayed() and self._norm(opt.text) == value:
                        driver.execute_script("arguments[0].click()", opt)
                        time.sleep(1.5)
                        return True
        except Exception:
            pass
        return False

    # ==================== 运费时效查询 ====================

    def test_SF_R001(self, driver):
        """R001：内地互寄（广州市黄埔区 <-> 南京市鼓楼区）填写完整信息后查询运费时效。"""
        cases = [
            ("SF_R001_001", ("黄埔", "广东省-广州市-黄埔区", "黄埔东苑"),
                            ("鼓楼", "江苏省-南京市-鼓楼区", "南京大学")),
            ("SF_R001_002", ("鼓楼", "江苏省-南京市-鼓楼区", "南京大学"),
                            ("黄埔", "广东省-广州市-黄埔区", "黄埔东苑")),
        ]
        for case_id, origin, dest in cases:
            actual = ""
            try:
                self._open_page(driver, "运费时效")
                self._pick_region(driver, "origion", origin[0], origin[1])
                self._fill_detail_address(driver, "origion", origin[2])
                self._pick_region(driver, "dests", dest[0], dest[1])
                self._fill_detail_address(driver, "dests", dest[2])
                self._set_weight_volume(driver, 5, ["20", "15", "25"])
                self._set_send_time(driver, mode="today")
                self._click_query(driver)
                actual = self._result_text(driver)
            except Exception as exc:
                actual = "执行异常：%s" % exc
            finally:
                self.take_screenshot(driver, "%s.png" % case_id)
                self._record(case_id, actual)

    def test_SF_R002(self, driver):
        """R002：始发地为中国香港九龙城区 -> 南京市鼓楼区，寄件时间选【此刻】。"""
        case_id = "SF_R002_001"
        actual = ""
        try:
            self._open_page(driver, "运费时效")
            self._pick_region(driver, "origion", "九龙", "九龙城", match="endswith", tab="港澳台")
            self._pick_region(driver, "dests", "鼓楼", "江苏省-南京市-鼓楼区")
            self._set_weight_volume(driver, 5, ["20", "15", "25"])
            self._set_send_time(driver, mode="now")
            self._click_query(driver)
            actual = self._result_text(driver)
        except Exception as exc:
            actual = "执行异常：%s" % exc
        finally:
            self.take_screenshot(driver, "%s.png" % case_id)
            self._record(case_id, actual)

    def test_SF_R003(self, driver):
        """R003：重量 100kg、体积不填、寄件时间为明天 15:00:00，查询后截图。"""
        case_id = "SF_R003_001"
        actual = ""
        try:
            self._open_page(driver, "运费时效")
            self._pick_region(driver, "origion", "九龙", "九龙城", match="endswith", tab="港澳台")
            self._pick_region(driver, "dests", "鼓楼", "江苏省-南京市-鼓楼区")
            self._set_weight_volume(driver, 100, None)
            self._set_send_time(driver, mode=1, time_text="15:00:00")
            self._click_query(driver)
            actual = self._result_text(driver)
        except Exception as exc:
            actual = "执行异常：%s" % exc
        finally:
            self.take_screenshot(driver, "%s.png" % case_id)
            self._record(case_id, actual)

    def test_SF_R004(self, driver):
        """R004：四组重量/体积组合，寄件时间为后天 08:00:00，查询后点【大件（20kg+）】。"""
        datasets = [("SF_R004_001", 19, ["5", "8", "6"]),
                    ("SF_R004_002", 20, ["5", "8", "6"]),
                    ("SF_R004_003", 19, ["100", "80", "90"]),
                    ("SF_R004_004", 20, ["100", "80", "90"])]
        for case_id, weight, volume in datasets:
            actual = ""
            try:
                self._open_page(driver, "运费时效")
                self._pick_region(driver, "origion", "九龙", "九龙城", match="endswith", tab="港澳台")
                self._pick_region(driver, "dests", "鼓楼", "江苏省-南京市-鼓楼区")
                self._set_weight_volume(driver, weight, volume)
                self._set_send_time(driver, mode=2, time_text="08:00:00")
                self._click_query(driver)
                heavy = self._click_result_tab(driver, "大件（20kg+）")
                actual = "重量%s 体积%s；点击【大件（20kg+）】：%s；%s" % (
                    weight, "*".join(volume), "成功" if heavy else "未找到该页签",
                    self._result_text(driver))
            except Exception as exc:
                actual = "执行异常：%s" % exc
            finally:
                self.take_screenshot(driver, "%s.png" % case_id)
                self._record(case_id, actual)

    def test_SF_R005(self, driver):
        """R005：其他服务依次点击【保价】【代收货款】【签单返还】【包装服务】，每次跳转后截图。"""
        services = ["保价", "代收货款", "签单返还", "包装服务"]
        for idx, name in enumerate(services):
            case_id = "SF_R005_%03d" % (idx + 1)
            actual = ""
            try:
                self._close_all_extra_tabs(driver)
                self._open_page(driver, "运费时效")
                main_handle = driver.current_window_handle
                ok = self._click_other_service(driver, name)
                time.sleep(2)
                actual = "点击【%s】：%s；跳转后页面标题：%s" % (
                    name, "跳转成功" if ok else "未找到入口", driver.title)
                self.take_screenshot(driver, "%s.png" % case_id)
                self._close_extra_tab(driver, main_handle)
            except Exception as exc:
                actual = "执行异常：%s" % exc
                try:
                    self.take_screenshot(driver, "%s.png" % case_id)
                except Exception:
                    pass
            finally:
                self._record(case_id, actual)

    # ==================== 服务网点查询 ====================

    def test_SF_R006(self, driver):
        """R006：上海市黄浦区 + 关键词“兴业太古汇”，展开网点详情并将地图缩放到【市】。"""
        case_id = "SF_R006_001"
        actual = ""
        try:
            self._open_page(driver, "服务网点")
            self._pick_anon_region(driver, 0, "黄浦", "上海市-上海市-黄浦区")
            typed = self._set_outlets_keyword(driver, "兴业太古汇", region_hint="黄浦区")
            self._click_query(driver, "button.search-btn")
            time.sleep(6)
            detail = self._click_center_marker(driver, name="南京路店")
            scale_before = self._map_scale(driver)
            clicked = self._click_zoom_level(driver, "市")
            time.sleep(3)
            actual = ("关键词输入：%s；展开网点详情：%s；点击缩放控制条中的【市】：%s；比例尺 %s→%s" % (
                "成功" if typed else "失败",
                detail or "未展开",
                "成功" if clicked else "未找到【市】",
                scale_before, self._map_scale(driver)))
        except Exception as exc:
            actual = "执行异常：%s" % exc
        finally:
            self.take_screenshot(driver, "%s.png" % case_id)
            self._record(case_id, actual)

    def test_SF_R007(self, driver):
        """R007：四组城市/关键词，展开网点详情并将缩放控制条拖动到最顶端（最大）后截图。"""
        datasets = [("SF_R007_001", "天河", "广东省-广州市-天河区", "天河花市", "龙步街店"),
                    ("SF_R007_002", "福田", "广东省-深圳市-福田区", "天虹商场", "耀华楼店"),
                    ("SF_R007_003", "玄武", "江苏省-南京市-玄武区", "新世界百货", "进香河路店"),
                    ("SF_R007_004", "西湖", "浙江省-杭州市-西湖区", "西城广场", "电信大楼店")]
        for case_id, kw, region, word, outlet in datasets:
            actual = ""
            try:
                self._open_page(driver, "服务网点")
                self._pick_anon_region(driver, 0, kw, region)
                typed = self._set_outlets_keyword(driver, word, region_hint=region.split("-")[-1])
                self._click_query(driver, "button.search-btn")
                time.sleep(6)
                detail = self._click_center_marker(driver, name=outlet)
                scale_before = self._map_scale(driver)
                dragged = self._drag_zoom_slider(driver)
                time.sleep(3)
                actual = ("区域%s 关键词%s（输入：%s）；展开网点详情：%s；"
                          "拖动缩放控制条至最顶端：%s；比例尺 %s→%s" % (
                              region, word, "成功" if typed else "失败",
                              detail or "未展开",
                              "成功" if dragged else "失败",
                              scale_before, self._map_scale(driver)))
            except Exception as exc:
                actual = "执行异常：%s" % exc
            finally:
                self.take_screenshot(driver, "%s.png" % case_id)
                self._record(case_id, actual)

    # ==================== 收寄标准查询 ====================

    def test_SF_R008(self, driver):
        """R008：广东深圳光明区 -> 江苏南京鼓楼区，托寄物品分别为电子琴、笔记本电脑。"""
        goods = [("SF_R008_001", "电子琴"), ("SF_R008_002", "笔记本电脑")]
        for case_id, item in goods:
            actual = ""
            try:
                self._open_page(driver, "收寄标准")
                self._pick_region_by_input(driver, "始发地", "光明", "广东省-深圳市-光明区")
                self._pick_region_by_input(driver, "目的地", "鼓楼", "江苏省-南京市-鼓楼区")
                picked = self._set_goods(driver, item)
                self._click_query(driver, "button.search-btn")
                actual = "托寄物品【%s】（联想选中：%s）查询结果：%s" % (
                    item, "成功" if picked else "失败", self._result_box_text(driver))
            except Exception as exc:
                actual = "执行异常：%s" % exc
            finally:
                self.take_screenshot(driver, "%s.png" % case_id)
                self._record(case_id, actual)

    def test_SF_R009(self, driver):
        """R009：深圳南山区 -> 中国香港湾仔区铜锣湾，寄件人个人/收件人公司，物品依次查询。"""
        goods = ["猫咪", "硫酸", "现金", "古董"]
        for idx, item in enumerate(goods):
            case_id = "SF_R009_%03d" % (idx + 1)
            actual = ""
            try:
                self._open_page(driver, "收寄标准")
                self._pick_region_by_input(driver, "始发地", "南山", "广东省-深圳市-南山区")
                self._pick_region_by_input(driver, "目的地", "铜锣湾", "铜锣湾",
                                           match="endswith", tab="港澳台")
                sender = self._select_identity(driver, "寄件人", "个人")
                receiver = self._select_identity(driver, "收件人", "公司")
                picked = self._set_goods(driver, item)
                self._click_query(driver, "button.search-btn")
                actual = ("寄件人身份：%s；收件人身份：%s；托寄物品【%s】（联想选中：%s）查询结果：%s" % (
                    "个人" if sender else "未设置", "公司" if receiver else "未设置",
                    item, "成功" if picked else "失败", self._result_box_text(driver)))
            except Exception as exc:
                actual = "执行异常：%s" % exc
            finally:
                self.take_screenshot(driver, "%s.png" % case_id)
                self._record(case_id, actual)

    # ==================== 服务范围查询 ====================

    def test_SF_R010(self, driver):
        """R010：两地区 x 乡/镇/街道（一次为空、一次选择）共四条用例。"""
        datasets = [("SF_R010_001", "番禺", "广东省-广州市-番禺区", None),
                    ("SF_R010_002", "番禺", "广东省-广州市-番禺区", "大石街道"),
                    ("SF_R010_003", "伽师", "新疆维吾尔自治区-喀什地区-伽师县", None),
                    ("SF_R010_004", "伽师", "新疆维吾尔自治区-喀什地区-伽师县", "米夏乡")]
        for case_id, kw, region, street in datasets:
            actual = ""
            try:
                self._open_page(driver, "服务范围")
                self._pick_anon_region(driver, 0, kw, region)
                if street:
                    self._select_street(driver, street)
                self._click_query(driver, "button.search-btn")
                actual = "收寄件区域%s；乡/镇/街道：%s；查询结果：%s" % (
                    region, street or "为空", self._result_box_text(driver))
            except Exception as exc:
                actual = "执行异常：%s" % exc
            finally:
                self.take_screenshot(driver, "%s.png" % case_id)
                self._record(case_id, actual)

    # test-code-end

    @staticmethod
    def take_screenshot(driver, file_name):
        timestamp = datetime.now().strftime( "%H%M%S%d%f" )[:-3]
        timestamped_file_name = f"{timestamp}_{file_name}"
        screenshots_dir = "screenshots"
        if not os.path.exists( screenshots_dir ):
            os.makedirs( screenshots_dir )
        screenshot_file_path = os.path.join( screenshots_dir, timestamped_file_name )
        driver.save_screenshot( screenshot_file_path )
