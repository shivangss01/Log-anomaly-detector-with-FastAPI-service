# One laptop: run FastAPI on a cloud VM, Locust on Windows

The documented Azure student VM was created and tested; see the actual
[independent load test report](INDEPENDENT_LOAD_BENCHMARK.md). For additional
testing, check current pricing, available credit and provider rules first.
If you are eligible, Azure for Students is a reasonable option:
https://azure.microsoft.com/en-in/free/students

If unavailable, ask a friend or college lab for a second authorized machine
or choose another budget-capped VM. Do not stress the public Render demo.

## Create the VM

Use the provider's portal. For Azure, see
https://learn.microsoft.com/en-us/azure/virtual-machines/linux/quick-create-portal.
Choose a dedicated temporary resource group, Ubuntu LTS, an available VM with
at least 2 GB RAM (4 GB preferred), and SSH key login. Inspect the estimated
cost and credit before creating. Set auto-shutdown. Use the same VM and
worker configuration for all V1 and V2 tests.

For security, configure inbound SSH (port 22) from your own public IP only.
For the measured HTTP workload, allow TCP 8000 **only from your public IP**;
do not enable public access from all addresses. Use the synthetic fixture only.
Remove the rule and delete the temporary resource group immediately afterwards.
Do not share cloud credentials or SSH private keys.

## Copy the upgraded project

On your Windows laptop, download and extract the V2 project ZIP. Open
PowerShell from its extracted source folder. If you have pushed the V2 branch,
cloning it inside the VM is also fine.

```powershell
# Replace these placeholders with the VM username, public IP and your local key.
scp -i "C:\\path\\to\\vm-key.pem" -r . azureuser@VM_PUBLIC_IP:~/log-detector
ssh -i "C:\\path\\to\\vm-key.pem" azureuser@VM_PUBLIC_IP
```

Inside the VM's SSH session:

```bash
cd ~/log-detector
sudo apt-get update
sudo apt-get install -y python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python generate_logs.py
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

Leave the VM session running. In a second SSH session record VM CPU usage,
memory, and system details during the test (e.g. top, free -h, lscpu).
Do not run Locust in the VM.

Then, from a different local PowerShell session in the project folder,
use the procedure in [TWO_MACHINE_LOAD_TEST.md](TWO_MACHINE_LOAD_TEST.md),
replacing the LAN address with your VM's authorized public IP. Confirm normal
HTTP requests succeed first, and start with 20 users; ramp gradually and stop
if resource limits or errors are reached. Record internet latency, bandwidth,
cloud VM hardware and laptop generator utilization. A WAN test can be
network-limited; don't compare it as if it were identical to the laptop-only
test in the original post.

When finished, stop Uvicorn, close the firewall rule, save the Locust results,
and delete the temporary resource group if you no longer need it. Verify
the resources are removed. The short independent benchmark was completed. Further monitored and repeated
load tests are required to determine the capacity ceiling.
