
import json
import time
import ctypes
import time
import requests

from dataclasses import dataclass
from typing import List, Optional
import dacite

import Hamlib

from n1mm_udp import N1MMUDP

Hamlib.rig_set_debug(1)

@dataclass
class SwitchBandConfig:
    freq_low: int
    freq_high: int
    antenna: int

@dataclass
class SwitchConfig:
    name: str
    url: str
    bandmap: List[SwitchBandConfig]

@dataclass
class N1MMUDPConfig:
    name: str
    address: str
    port: int

@dataclass
class RigConfig:
    device: str
    speed: int
    model: int
    switch: Optional[SwitchConfig]
    n1mm_udp: Optional[N1MMUDPConfig]

class AntLogic:
    def __init__(self, *, cfg, log, mqtt):
        self.log = log
        self.cfg = cfg or {}
        self.mqtt = mqtt
        
        self.rig_cfg = dacite.from_dict(RigConfig, cfg["rig"])

        self.mqtt.subscribe_default_callback(self.handle_mqtt_data)

        self.selected_antenna = None
        self.selected_antenna_time = None
        
        self.n1mm_udp = None
        if self.rig_cfg.n1mm_udp:
            self.n1mm_udp = N1MMUDP(ip=self.rig_cfg.n1mm_udp.address, port=self.rig_cfg.n1mm_udp.port)
        
    def handle_mqtt_data(self, topic, payload):
        #self.log.info("got mqtt data on %s: %s", topic, payload)
        try:
            j = json.loads(payload)
        except Exception as ex:
            self.log.warning("Failed to decode JSON from MQTT: %s", ex)
            return

    def switch_request(self, url):
        try:
            resp = requests.get(url, timeout=5)
        except requests.exceptions.RequestException as ex:
            self.log.info("Failed to query switch: %s", ex)
            return None
        
        if resp.status_code != 200:
            self.log.info("Failed to query switch, response not 200: %s", resp)
            return None

        # self.log.info("Got: %s", resp.text)
        a = resp.text.split('|')
        if len(a) != 5:
            self.log.info("Failed to query switch, unexpected number of elements: %s", resp.text)
            return None
        
        resp_code = a[2]
        if resp_code != "OK":
            self.log.warning("Failed to operate switch, error: %s", resp_code)
            return None

        state = int(a[3])
        return state

    def antenna_get_state(self, antenna_id):
        url = self.rig_cfg.switch.url.strip("/") + f"/relaystate/get/{antenna_id}"
        #self.log.info("fetching: %r", url)
        state = self.switch_request(url)
        if state == None:
            return None
        if state == 1:
            # self.log.debug("correct antenna set")
            return True
        return False

    def antenna_select(self, antenna_id):
        url = self.rig_cfg.switch.url.strip("/") + f"/relaycontrol/on/{antenna_id}"
        self.log.info("fetching: %r", url)
        state = self.switch_request(url)
        if state == None:
            return None
        if state == 2:
            self.log.info("correct antenna set")
            return True
        return False

    def antenna_disable_auto(self):
        url = self.rig_cfg.switch.url.strip("/") + "/setswitch.htm?ga&set=0"
        self.log.info("Disabling automatic control on switch")
        try:
            resp = requests.get(url, timeout=5)
        except requests.exceptions.RequestException as ex:
            self.log.info("Failed to query switch: %s", ex)
            return None
        
        if resp.status_code != 200:
            self.log.info("Failed to query switch, response not 200: %s", resp)
            return None
        return True

    def ensure_tx_antenna(self, freq, band):
        if self.selected_antenna_time: # and time.monotonic() - self.selected_antenna_time < 10:
            if self.selected_antenna == band:
                self.log.debug("Freq %r - band was correct %.1f s ago", freq, time.monotonic() - self.selected_antenna_time)
                return

        self.log.info("Freq %r - ensuring antenna band %r", freq, band)
        
        if self.selected_antenna_time is None:
            # that check doesn't work, we won't disable after the switch has been rebooted
            self.antenna_disable_auto()

        is_antenna_enabled = self.antenna_get_state(band.antenna)
        success = False
        if is_antenna_enabled == False:
            success = self.antenna_select(band.antenna)
        elif is_antenna_enabled == True:
            success = True
        elif is_antenna_enabled == None:
            self.selected_antenna_time = None

        if success:
            self.selected_antenna_time = time.monotonic()
            self.selected_antenna = band

    def consider_tx_freq(self, freq):
        if not freq or freq < 1:
            return
        for band in self.rig_cfg.switch.bandmap:
            #self.log.info("considering freq %r vs band %r", freq, band)
            if freq >= band.freq_low and freq <= band.freq_high:
                self.ensure_tx_antenna(freq, band)
                return

    def iteration(self):
        try:
            rig = Hamlib.Rig(self.rig_cfg.model)
            rig.set_conf("rig_pathname", self.rig_cfg.device)
            rig.set_conf("serial_speed", str(self.rig_cfg.speed))
            rig.set_conf("cache_timeout", "100")
            rig.set_conf("poll_interval", "300")
            rig.use_cached_freq = False
            result = rig.open()
            self.log.debug("Opened rig: %s, result: %r", self.rig_cfg.device, result)
        except Exception as ex:
            self.log.info("Failed to open rig: %s", ex)
            return
        
        freq_str = None
        freq_str_prev = None
        while True:
            vfo_main = rig.get_vfo_info(Hamlib.RIG_VFO_MAIN)
            vfo_sub = rig.get_vfo_info(Hamlib.RIG_VFO_SUB)
            vfo_tx = rig.get_vfo_info(Hamlib.RIG_VFO_TX)
            vfo_main_status = vfo_main[2]
            vfo_main_status2 = vfo_main[3]
            if vfo_main_status == 8 or vfo_main_status2 > 140737334722576:
                self.log.info("Rig not connected, closing (status %r, status2 %r)", vfo_main_status, vfo_main_status2)
                rig.close()
                return
            vfo_main_freq = vfo_main[4] / 1000.0
            vfo_sub_freq = vfo_sub[4] / 1000.0
            vfo_tx_freq = vfo_tx[4] / 1000.0
            if vfo_main_freq < 1:
                self.log.debug("Frequency reported < 1, assuming no connection, reconnecting")
                break
            #tx_ant_l = rig.get_ant(0, Hamlib.RIG_VFO_TX)
            #tx_ant = tx_ant_l[1]
            #self.log.info("tx ant: %r", tx_ant)
            #self.log.info("freq: vfo_main %r vfo_sub %r vfo_tx %r", vfo_main, vfo_sub, vfo_tx)
            if vfo_tx_freq < 1:
                freq_str = "unknown"
            else:
                freq_str = f"main {vfo_main_freq} sub {vfo_sub_freq} tx {vfo_tx_freq}"
            
            if freq_str and freq_str != freq_str_prev:
                self.log.info("freq: %s", freq_str)
                freq_str_prev = freq_str
            
            if vfo_tx_freq >= 1:
                self.n1mm_udp.frequency(freq_hz=vfo_tx_freq*1000)
                self.consider_tx_freq(vfo_tx_freq)
            time.sleep(0.3)
        
        rig.close()
        time.sleep(3)

    def run(self):
        self.log.info("Running")
        
        while True:
            self.iteration()
            time.sleep(5)
