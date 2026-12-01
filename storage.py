try:
    import ujson as json
except ImportError:
    import json

from config import HRV_HISTORY_FILE


def _open_history(mode):
    try:
        return open(HRV_HISTORY_FILE, mode)
    except OSError:
        return open("/" + HRV_HISTORY_FILE, mode)


def _validate_record(record):
    required = ("timestamp", "MEAN_HR", "MEAN_PPI", "RMSSD", "SDNN")
    if not isinstance(record, dict) or any(key not in record for key in required):
        raise ValueError("HRV history contains an invalid record")
    if record["timestamp"] is not None and not isinstance(record["timestamp"], str):
        raise ValueError("HRV record timestamp must be text or null")
    for key in ("MEAN_HR", "MEAN_PPI", "RMSSD", "SDNN"):
        if record[key] is not None and not isinstance(record[key], (int, float)):
            raise ValueError("HRV record metrics must be numeric or null")


def load_hrv_history(patient_name=None):
    try:
        history_file = _open_history("r")
    except OSError as error:
        if error.args and error.args[0] == 2:
            return []
        raise

    with history_file:
        records = json.load(history_file)
    if not isinstance(records, list):
        raise ValueError("HRV history must contain a JSON list")
    for record in records:
        _validate_record(record)
    if patient_name is not None:
        return [
            record
            for record in records
            if record.get("PATIENT_NAME") == patient_name
        ]
    return records


def save_hrv_record(record):
    _validate_record(record)
    records = load_hrv_history()
    records.append(record)

    history_file = _open_history("w")
    with history_file:
        json.dump(records, history_file)
    return records


def clear_hrv_history(patient_name=None):
    if patient_name is not None:
        records = [
            record
            for record in load_hrv_history()
            if record.get("PATIENT_NAME") != patient_name
        ]
    else:
        records = []

    history_file = _open_history("w")
    with history_file:
        json.dump(records, history_file)
