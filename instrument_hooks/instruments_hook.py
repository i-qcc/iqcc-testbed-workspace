from iqcc_cloud_client.runtime import get_visa_client, get_url

from qcodes_contrib_drivers.drivers.QDevil.QSwitch import QSwitch
from qcodes_contrib_drivers.drivers.QDevil.QDAC2 import QDac2
from qcodes.instrument_drivers.Keithley import Keithley2450

from skrf.vi.vna.keysight import FieldFox

# Direct VISA to SMU
# smu = get_visa_client("SMU")
# print(smu.query("*IDN?"))

# # alternatively Qcodes to SMU 
smu = Keithley2450("keithley", f"TCPIP::{get_url('SMU')}::5025::SOCKET")
smu.close()

# Direct VISA to VNA
vna = get_visa_client("VNA")
print(vna.query("*IDN?"))

# alternatively scikit-rf driver to VNA
vna = FieldFox(address=f"TCPIP::{get_url('VNA')}::5025::SOCKET", backend="@py")
print("Connected to:", vna.query("*IDN?"))

qdac = QDac2(name="qdac", address=f"TCPIP::{get_url('QDAC')}::5025::SOCKET", visalib="@py")
qdac.close()

qswitch = QSwitch(
    name="qswitch1",
    address=get_url("QSWITCH")
)
qswitch.close()