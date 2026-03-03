#!/usr/bin/python3

import argparse
import os
import yaml
import logging
from logging.handlers import TimedRotatingFileHandler

from mqtt_client import mqttClient
from logic import AntLogic

CONFIGFILE = "autoant.yaml"
APPNAME = "autoant"

# parse command line
parser = argparse.ArgumentParser()
parser.add_argument("--config", metavar="config", default=CONFIGFILE, help="YAML configuration file")
parser.add_argument("--debug", action='store_true', help="enable verbose logging")
args = parser.parse_args()

class Loader(yaml.SafeLoader):
    def __init__(self, stream):
        self._root = os.path.split(stream.name)[0]
        super(Loader, self).__init__(stream)

    def include(self, node):
        filename = os.path.join(self._root, self.construct_scalar(node))
        with open(filename, 'r') as f:
            return yaml.load(f, Loader)

Loader.add_constructor('!include', Loader.include)


# Read the config file
with open(args.config, 'r') as ymlfile:
    cfg = yaml.load(ymlfile, Loader=Loader)

# Use ConfigParser to pick out the settings
DEBUG = cfg["global"].get("debug")
LOGFILE = cfg["global"].get("logfile")
cfg_mqtt = cfg["mqtt"]


LOGFORMAT = '%(asctime)-15s %(message)s'
log_formatter = logging.Formatter(LOGFORMAT)

log = logging.getLogger(APPNAME)
if DEBUG:
    log.setLevel(logging.DEBUG)
else:
    log.setLevel(logging.INFO)
log_handler = TimedRotatingFileHandler(LOGFILE,
                                       when="w0",
                                       interval=1,
                                       backupCount=5)
log_handler.setFormatter(log_formatter)
log.addHandler(log_handler)

log.info("Starting " + APPNAME)
log.info("INFO MODE")
log.debug("DEBUG MODE")


if __name__ == '__main__':
    mqtt = mqttClient("autoant", cfg.get("mqtt", {}))
    aa = AntLogic(cfg=cfg.get("autoant"), log=log, mqtt=mqtt)
    aa.run()

