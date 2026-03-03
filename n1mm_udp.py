import socket
import xml.etree.ElementTree as ET
import time

class N1MMUDP:
    def __init__(self, *, ip: str, port: int) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_ip = ip
        self.udp_port = port
        self.freq_hz: float = 0.0
        self.last_sent = time.monotonic()
        self.send_interval = 3.5
        self.next_send = 0.0
    
    # Function to construct XML message
    def construct_rig_xml_message(self, *, freq_hz: float) -> bytes:
        freq_s = "%.0f" % (freq_hz/10)

        root = ET.Element("RadioInfo")
        ET.SubElement(root, "app").text = "autoant"
        ET.SubElement(root, "StationName").text = "autoant"
        ET.SubElement(root, "RadioNr").text = "1"
        ET.SubElement(root, "Freq").text = freq_s  # in 10 hz
        ET.SubElement(root, "TXFreq").text = freq_s

        # Convert XML tree into string
        message = ET.tostring(root, encoding="utf-8", method="xml")
        message = b'<?xml version="1.0" encoding="utf-8"?>' + message

        return message

    # Function to send UDP message
    def send_udp_message(self, xml_message: bytes, ip_address: str, port: int) -> None:
        #print(f"Message: \n{xml_message}\n")
        #sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.sendto(xml_message, (ip_address, port))
        #print(f"Message sent to {ip_address}:{port}")

    def send_frequency(self) -> None:
        msg = self.construct_rig_xml_message(freq_hz = self.freq_hz)
        self.send_udp_message(msg, self.udp_ip, self.udp_port)
        self.last_sent = time.monotonic()
        self.next_send = self.last_sent + self.send_interval

    def frequency(self, *, freq_hz: float):
        if abs(freq_hz - self.freq_hz) < 1000 and time.monotonic() < self.next_send:
            return

        self.freq_hz = freq_hz
        self.send_frequency()

# Main execution
if __name__ == "__main__":
    o = N1MMUDP(ip="10.0.0.514", port=15049)
    o.frequency(freq_hz=14104000)
