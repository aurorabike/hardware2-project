# Networking
SSID = "WLAN SSID"
PASSWORD = "WLAN PASSWORD"
BROKER_IP = "Own_Broker_IP"
BROKER_PORT = 21883

# Hardware
SW0_PIN = 9
SW1_PIN = 8
SW2_PIN = 7
ADC_0_PIN = 26
ROT_A_PIN = 10
ROT_B_PIN = 11
ROT_SWITCH_PIN = 12

# timing
SAMPLE_RATE = 250  # 250hz / 250 times per second
MS_PER_SECOND = 1000
SECONDS_PER_MINUTE = 60
FIFO_SECONDS = 2  # seconds of samples the FIFO can buffer

# filtering and beat detection
SMA_WINDOW = 5
THRESHOLD_PERCENT = 70  # threshold position between min and max
THRESHOLD_PERIOD_SAMPLES = SAMPLE_RATE  # threshold is updated once per second
PERCENT_DIVISOR = 100

# Heart rate values
MIN_HEART_RATE = 50
MAX_HEART_RATE = 200
MIN_PPI_MS = SECONDS_PER_MINUTE * MS_PER_SECOND // MAX_HEART_RATE  # 300 ms
MAX_PPI_MS = SECONDS_PER_MINUTE * MS_PER_SECOND // MIN_HEART_RATE  # 1200 ms

# HRV
MAX_PPI_COUNT = 30  # recent PPIs kept
MIN_PPI_FOR_HRV = 3
