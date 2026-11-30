import time

try:
    import ujson as json
except ImportError:
    import json

from config import (
    BROKER_IP,
    BROKER_PORT,
    KUBIOS_REQUEST_TOPIC,
    KUBIOS_RESPONSE_TIMEOUT_MS,
    KUBIOS_RESPONSE_TOPIC,
    MQTT_PASSWORD,
    MQTT_USERNAME,
    PASSWORD,
    SSID,
    WIFI_CONNECT_TIMEOUT_MS,
)


def _connect_wifi():
    if not SSID or SSID == "WLAN SSID" or PASSWORD == "WLAN PASSWORD":
        raise RuntimeError("Configure Wi-Fi credentials in config.py")

    import network

    wlan = network.WLAN(network.STA_IF)
    if not wlan.active():
        wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(SSID, PASSWORD)
        started = time.ticks_ms()
        while not wlan.isconnected():
            if time.ticks_diff(time.ticks_ms(), started) >= WIFI_CONNECT_TIMEOUT_MS:
                raise OSError("Wi-Fi connection timed out")
            time.sleep_ms(100)


def request_kubios_analysis(measurement):
    if not BROKER_IP or not BROKER_PORT:
        raise RuntimeError("Configure MQTT broker IP and port in config.py")

    _connect_wifi()

    from umqtt.simple import MQTTClient

    response = [None]
    received = [False]

    def on_message(topic, payload):
        decoded = json.loads(payload)
        if not isinstance(decoded, (dict, list)):
            raise ValueError("Kubios response must be a JSON object or array")
        response[0] = decoded
        received[0] = True

    client = MQTTClient(
        "hardware2-kubios-pico",
        BROKER_IP,
        port=BROKER_PORT,
        user=MQTT_USERNAME or None,
        password=MQTT_PASSWORD or None,
    )
    client.set_callback(on_message)
    connected = False
    try:
        client.connect()
        connected = True
        client.subscribe(KUBIOS_RESPONSE_TOPIC)
        client.check_msg()
        received[0] = False
        response[0] = None
        client.publish(KUBIOS_REQUEST_TOPIC, json.dumps(measurement))

        started = time.ticks_ms()
        while not received[0]:
            if (
                time.ticks_diff(time.ticks_ms(), started)
                >= KUBIOS_RESPONSE_TIMEOUT_MS
            ):
                raise OSError("Timed out waiting for Kubios MQTT response")
            client.check_msg()
            if not received[0]:
                time.sleep_ms(100)
        return response[0]
    finally:
        if connected:
            client.disconnect()
