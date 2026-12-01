import time

try:
    import ujson as json
except ImportError:
    import json

from config import (
    BROKER_IP,
    BROKER_PORT,
    DATABASE_DEVICE_TOPIC,
    DATABASE_PATIENT_LIST_TOPIC,
    DATABASE_PATIENT_TOPIC,
    DATABASE_RECORD_TOPIC,
    DATABASE_RESPONSE_TIMEOUT_MS,
    DATABASE_RESPONSE_TOPIC,
    DEVICE_NAME,
    KUBIOS_REQUEST_TOPIC,
    KUBIOS_RESPONSE_TIMEOUT_MS,
    KUBIOS_RESPONSE_TOPIC,
    MIN_VALID_CLOCK_YEAR,
    PASSWORD,
    PATIENT_NAMES,
    SSID,
    WIFI_CONNECT_TIMEOUT_MS,
)

UNIX_EPOCH_OFFSET_SECONDS = 946684800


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
    return wlan


def _pico_mac_address(wlan):
    try:
        import ubinascii
    except ImportError:
        import binascii as ubinascii

    return ubinascii.hexlify(wlan.config("mac")).decode().upper()


def sync_device_time():
    _connect_wifi()

    try:
        import ntptime
    except ImportError:
        raise RuntimeError("MicroPython ntptime module is unavailable")

    ntptime.settime()
    if time.localtime()[0] < MIN_VALID_CLOCK_YEAR:
        raise RuntimeError("NTP did not set the device clock")


def _helsinki_utc_offset(utc_time):
    month, day, hour = utc_time[1:4]
    if month < 3 or month > 10:
        return 2
    if 3 < month < 10:
        return 3

    last_day = 31
    last_weekday = (utc_time[6] + last_day - day) % 7
    last_sunday = last_day - ((last_weekday + 1) % 7)
    if month == 3 and (
        day > last_sunday or (day == last_sunday and hour >= 1)
    ):
        return 3
    if month == 10 and (
        day < last_sunday or (day == last_sunday and hour < 1)
    ):
        return 3
    return 2


def _find_json_value(value, aliases, depth=0):
    if depth > 8:
        return None

    if isinstance(value, dict):
        for key, child in value.items():
            normalized = (
                str(key)
                .lower()
                .replace("_", "")
                .replace("-", "")
                .replace(" ", "")
            )
            if normalized in aliases:
                return child
        for child in value.values():
            found = _find_json_value(child, aliases, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_json_value(child, aliases, depth + 1)
            if found is not None:
                return found
    return None


def helsinki_timestamp():
    utc_time = time.gmtime()
    if utc_time[0] < MIN_VALID_CLOCK_YEAR:
        return None

    offset = _helsinki_utc_offset(utc_time)
    local_time = time.gmtime(time.time() + offset * 60 * 60)
    timezone = "+03:00" if offset == 3 else "+02:00"
    return "%04d-%02d-%02dT%02d:%02d:%02d%s" % (
        local_time[0],
        local_time[1],
        local_time[2],
        local_time[3],
        local_time[4],
        local_time[5],
        timezone,
    )


def unix_timestamp():
    current_time = time.gmtime()
    if current_time[0] < MIN_VALID_CLOCK_YEAR:
        return None

    timestamp = int(time.time())
    epoch_year = time.gmtime(0)[0]
    if epoch_year == 2000:
        timestamp += UNIX_EPOCH_OFFSET_SECONDS
    elif epoch_year != 1970:
        raise RuntimeError("Unsupported device clock epoch")
    return timestamp


def _find_patient_id(value, patient_name, depth=0):
    if depth > 8:
        return None

    if isinstance(value, dict):
        patient_id = None
        response_name = None
        for key, child in value.items():
            normalized = (
                str(key)
                .lower()
                .replace("_", "")
                .replace("-", "")
                .replace(" ", "")
            )
            if normalized in ("patientid", "id"):
                patient_id = child
            elif normalized in ("patientname", "name"):
                response_name = child

        if (
            patient_id is not None
            and response_name is not None
            and str(response_name).strip().lower() == patient_name.strip().lower()
        ):
            return patient_id

        for child in value.values():
            found = _find_patient_id(child, patient_name, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_patient_id(child, patient_name, depth + 1)
            if found is not None:
                return found
    return None


def _database_request(client, response, topic, payload, should_cancel=None):
    if should_cancel is not None and should_cancel():
        raise OSError("Database request cancelled")
    response[0] = None
    client.check_msg()
    response[0] = None
    client.publish(topic, json.dumps(payload))

    started = time.ticks_ms()
    while response[0] is None:
        if should_cancel is not None and should_cancel():
            raise OSError("Database request cancelled")
        if (
            time.ticks_diff(time.ticks_ms(), started)
            >= DATABASE_RESPONSE_TIMEOUT_MS
        ):
            raise OSError("Timed out waiting for database response")
        client.check_msg()
        if response[0] is None:
            time.sleep_ms(100)
    return response[0]


def _require_database_ok(response):
    if not isinstance(response, dict):
        raise RuntimeError("Database did not confirm the record")

    message = response.get("message")
    if not isinstance(message, str) or message.strip().lower() != "ok":
        raise RuntimeError(
            message if isinstance(message, str) and message else
            "Database did not confirm the record"
        )


def save_measurement_to_database(
    measurement,
    kubios_result,
    patient_name,
    should_cancel=None,
):
    patient_name = patient_name.strip()
    if patient_name not in PATIENT_NAMES:
        raise ValueError("Selected patient is not configured")
    if not DEVICE_NAME.strip():
        raise RuntimeError("Set DEVICE_NAME in config.py")
    if not BROKER_IP or not BROKER_PORT:
        raise RuntimeError("Configure MQTT broker IP and port in config.py")

    wlan = _connect_wifi()
    mac_address = _pico_mac_address(wlan)

    from umqtt.simple import MQTTClient

    response = [None]

    def on_message(topic, payload):
        decoded = json.loads(payload)
        if not isinstance(decoded, (dict, list)):
            raise ValueError("Database response must be a JSON object or array")
        response[0] = decoded

    client = MQTTClient(
        "hardware2-db-" + mac_address[-6:],
        BROKER_IP,
        port=BROKER_PORT,
    )
    client.set_callback(on_message)
    connected = False
    try:
        client.connect()
        connected = True
        client.subscribe(DATABASE_RESPONSE_TOPIC)
        _database_request(
            client,
            response,
            DATABASE_DEVICE_TOPIC,
            {"mac": mac_address, "device_name": DEVICE_NAME},
            should_cancel,
        )

        patients = _database_request(
            client,
            response,
            DATABASE_PATIENT_LIST_TOPIC,
            {"mac": mac_address},
            should_cancel,
        )
        patient_id = _find_patient_id(patients, patient_name)
        if patient_id is None:
            _database_request(
                client,
                response,
                DATABASE_PATIENT_TOPIC,
                {"mac": mac_address, "patient_name": patient_name},
                should_cancel,
            )
            patients = _database_request(
                client,
                response,
                DATABASE_PATIENT_LIST_TOPIC,
                {"mac": mac_address},
                should_cancel,
            )
            patient_id = _find_patient_id(patients, patient_name)
        if patient_id is None:
            raise RuntimeError("Patient ID missing from database response")

        timestamp = measurement.get("timestamp_epoch")
        if not isinstance(timestamp, int) or timestamp <= 0:
            raise ValueError("Database record requires a synchronized timestamp")

        mean_hr = _find_json_value(
            kubios_result,
            ("meanhr", "meanheartrate", "meanhrbpm", "heartrate", "hr"),
        )
        if mean_hr is None:
            mean_hr = measurement.get("MEAN_HR")
        if mean_hr is None:
            raise ValueError("Database record requires mean_hr")

        record_payload = {
            "mac": mac_address,
            "timestamp": timestamp,
            "mean_hr": mean_hr,
            "patient_id": patient_id,
            "patient_name": patient_name,
        }
        optional_metrics = (
            (
                "mean_ppi",
                ("meanppi", "meanppims", "meanpulseinterval", "meanrr", "meanrrms"),
                measurement.get("MEAN_PPI"),
            ),
            ("rmssd", ("rmssd",), measurement.get("RMSSD")),
            ("sdnn", ("sdnn",), measurement.get("SDNN")),
            ("sns", ("sns", "snsindex"), None),
            ("pns", ("pns", "pnsindex"), None),
        )
        for field, aliases, local_value in optional_metrics:
            value = _find_json_value(kubios_result, aliases)
            if value is None:
                value = local_value
            if value is not None:
                record_payload[field] = value

        record_response = _database_request(
            client,
            response,
            DATABASE_RECORD_TOPIC,
            record_payload,
            should_cancel,
        )
        _require_database_ok(record_response)
    finally:
        if connected:
            client.disconnect()


def request_kubios_analysis(measurement, should_cancel=None):
    if not BROKER_IP or not BROKER_PORT:
        raise RuntimeError("Configure MQTT broker IP and port in config.py")

    wlan = _connect_wifi()
    mac_address = _pico_mac_address(wlan)
    ppi_intervals = measurement.get("PPIS")
    if not isinstance(ppi_intervals, list) or not ppi_intervals:
        raise ValueError("Kubios request requires PPI intervals")

    from umqtt.simple import MQTTClient

    response = [None]
    received = [False]

    def on_message(topic, payload):
        decoded = json.loads(payload)
        if not isinstance(decoded, dict):
            raise ValueError("Kubios response must be a JSON object")
        if decoded.get("mac") != mac_address:
            return
        response[0] = decoded
        received[0] = True

    client = MQTTClient(
        "hardware2-kubios-pico",
        BROKER_IP,
        port=BROKER_PORT,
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
        request = {
            "mac": mac_address,
            "type": "RRI",
            "data": ppi_intervals,
            "analysis": {"type": "readiness"},
        }
        client.publish(KUBIOS_REQUEST_TOPIC, json.dumps(request))

        started = time.ticks_ms()
        while not received[0]:
            if should_cancel is not None and should_cancel():
                raise OSError("Kubios request cancelled")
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
