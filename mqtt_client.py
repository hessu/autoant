
APPNAME = 'mqtt-ruuvi'

import logging
import logging.config
import threading
import time
import paho.mqtt.client as mqtt
import ssl

class mqttClient:
    def __init__(self, purpose, mqtt_cfg, identity = APPNAME, additional_metrics = []):
        self.purpose = purpose
        self.identity = identity
        self.log = logging.getLogger('mqtt_%s' % purpose)
        self.log_prefix = "MQTT %s" % purpose
        self.log.info("%s thread initializing with identity %s", self.log_prefix, identity)
        self.mqtt_cfg = mqtt_cfg
        
        self.metric_topics = self.__config_topics(additional_metrics)
        self.values = {}
        
        self.callbacks = {}
        self.default_callbacks = []
        
        self.connected = False
        self.client = None
        
        t = threading.Thread(target=self.mqtt_thread)
        t.daemon = True
        t.start()
    
    def subscribe_topic_callback(self, topic, callback):
        if topic not in self.callbacks:
            self.callbacks[topic] = []
        
        self.callbacks[topic].append(callback)
    
    def subscribe_default_callback(self, callback):
        self.default_callbacks.append(callback)
    
    def publish(self, topic, message, qos=1, retain=False):
        self.log.info("%s publishing on %s: '%s'", self.log_prefix, topic, message)
        if self.client:
            try:
                self.client.publish(topic, payload=message, qos=qos, retain=retain)
                return True
            except Exception as e:
                self.log.info("%s publish on %s failed: %s", self.log_prefix, topic, e)
                
        return False
        
    def __config_topics(self, additional_metrics):
        topics = {}
    
        for m in additional_metrics:
            self.log.info("%s metric: %r", self.log_prefix, m)
            
            h = additional_metrics[m]
            if h.get('source') != 'mqtt':
                continue
            
            topic = h.get('topic')
            if not topic:
                continue
                
            h['key'] = m
            topics[topic] = h
            self.log.info("%s key '%s' following '%s'", self.log_prefix, m, topic)
        
        return topics
    
    def on_mqtt_message(self, client, userdata, message):
        """
        New MQTT message received
        """
        topic = message.topic
        try:
            payload = message.payload.decode("ascii")
        except Exception as e:
            self.log.info("%s message ascii decoding fail on %r: %s", self.log_prefix, topic, e)
            return
        
        self.log.debug("%s message on %s: %s", self.log_prefix, topic, payload)
        
        # update watched values values
        if topic in self.metric_topics:
            try:
                value = float(payload)
            except Exception as e:
                self.log.info("%s message float decoding fail on %r: %s", self.log_prefix, topic, e)
                return
            
            h = self.metric_topics[topic]
            
            self.log.debug("%s metric %s: %d", self.log_prefix, topic, value)
            
            self.values[h['key']] = {'value': value, 'time': int(time.time())}
        
        # update with callback
        if topic in self.callbacks:
            for c in self.callbacks[topic]:
                c(topic, payload)
        elif self.default_callbacks:
            for c in self.default_callbacks:
                c(topic, payload)
            
    
    def on_mqtt_subscribe(self, client, obj, mid, granted_qos):
        self.log.info("%s subscribed mid %r with qos %r", self.log_prefix, mid, str(granted_qos))
            
    def on_mqtt_connect(self, client, userdata, flags, rc):
        self.log.info("%s connected: %r", self.log_prefix, rc)
        try:
            sub = self.mqtt_cfg.get('subscribe', [])
            sub += self.callbacks.keys()
            if sub:
                self.client.subscribe([(k, 0) for k in sub])
                self.log.info("%s subscribed: %r", self.log_prefix, sub)
        except Exception as e:
            self.log.info("%s subscription error: %s", self.log_prefix, e)
        
        self.connected = True
        
    def on_mqtt_disconnect(self, client, userdata, rc=0):
        self.log.info("%s disconnected: %r", self.log_prefix, rc)
        self.connected = False
        
    def mqtt_thread(self):
        self.log.info("%s thread started", self.log_prefix)
        
        backoff = backoff_initial = 0.5
        backoff_max = 10
        
        # Oops, connection and subscription may happen before other threads
        # have told us what to subscribe to. Temporary workaround: wait
        # a bit. Actual fix: subscribe to things as required later.
        time.sleep(1)

        while True:
            try:
                self.client = mqtt.Client(client_id=self.mqtt_cfg.get('client_id', self.identity))
                self.client.on_connect = self.on_mqtt_connect
                self.client.on_disconnect = self.on_mqtt_disconnect
                self.client.on_subscribe = self.on_mqtt_subscribe
                
                if 'username' in self.mqtt_cfg:
                    self.client.username_pw_set(self.mqtt_cfg['username'], password=self.mqtt_cfg.get('password'))
                    
                if 'cert' in self.mqtt_cfg and 'key' in self.mqtt_cfg:
                    self.client.tls_set(ca_certs=self.mqtt_cfg.get('cacert'), certfile=self.mqtt_cfg.get('cert'),
                            keyfile=self.mqtt_cfg.get('key'), cert_reqs=ssl.CERT_REQUIRED,
                            tls_version=ssl.PROTOCOL_TLSv1_2, ciphers=None)
                    self.client.tls_insecure_set(False)
                    
                self.client.connect(self.mqtt_cfg['host'], port=self.mqtt_cfg['port'], keepalive=30)
            except Exception as e:
                self.log.error("%s init exception: %r", self.log_prefix, e)
                time.sleep(backoff)
                backoff = min(backoff * 4, backoff_max)
                continue
            
            backoff = backoff_initial
            self.log.info("%s connected", self.log_prefix)
            self.client.on_message = self.on_mqtt_message
            
            self.client.loop_start()
            
            going = True
            
            time.sleep(1)
            
            while going:
                time.sleep(10)
