# Azure benchmark environment — recoverable reference

This directory preserves a **sanitized infrastructure-as-code reference** for
the actual Azure VM used on 18 December 2026. The resource group's export
and the disk overview were inspected while the VM was deallocated.
The original disk was **not** copied. There is no cloud deployment or
automatically running workflow associated with this directory.

## What is preserved

- [Observed configuration](observed-configuration.json): hardware, Ubuntu image,
  disk, subnet, IP type, network interface, security rules and inventory.
- [ARM template](azuredeploy.json): recreate the VM, managed OS disk, SSH public
  key resource, virtual network/subnet, network security group, NIC and public IPv4.
- [Bootstrap script](bootstrap-vm.sh): install the existing application runtime
  and regenerate the fixed-seed synthetic access log.
- Existing [staged benchmark report](../../docs/STAGED_LOAD_BENCHMARK.md),
  [raw trials and telemetry](../../reports/staged_load_raw/), application
  source, requirements, tests, and benchmark scripts.

The live deployment had a second restricted inbound rule for TCP 8080.
The reconstruction deliberately omits this rule: the completed staged
experiment used SSH forwarding to port 8000 instead of a public HTTP
endpoint. SSH is limited to a supplied single IPv4 /32. Keys, account and
subscription identifiers, public IP addresses, and real logs are not in the
template. The restored VM will have a new public IP and host key.

The original OS was Ubuntu Server 24.04 LTS; the observed image selector
was `latest`. Reprovisioning may install updated image and Python packages.
A restored VM is not a byte-for-byte image or a guarantee of the original
performance results. Any uncommitted files, SSH history, machine-local
settings or other data that existed only on the original VM are not backed up.

## Restore only when needed (creates billable Azure resources)

Check the Azure for Students credit and current prices first. No deployment
is needed to read any of the saved evidence. Before deleting the original
resource group, separately copy any machine-local files you specifically want
to keep. Azure managed disk snapshots also cost money; this reference does
not create a snapshot or keep any paid cloud copy.

In an Azure CLI authenticated to your own subscription, from the repository
root in PowerShell:

```powershell
$Region = "indiasouthcentral"
$Group = "log-anomaly-restore-rg"
# If needed, create a new SSH key locally with ssh-keygen -t ed25519.
$Key = (Get-Content "$HOME/.ssh/id_ed25519.pub" -Raw).Trim()
$MyIP = (Invoke-RestMethod "https://api.ipify.org").Trim()
# The value passed here must be the PUBLIC key; protect the private key.
# Ensure $Group is new and dedicated to this benchmark.
az group create --name $Group --location $Region
az deployment group validate --resource-group $Group --template-file infra/azure/azuredeploy.json --parameters sshPublicKey="$Key" sshClientIPv4="$MyIP"
az deployment group what-if --resource-group $Group --template-file infra/azure/azuredeploy.json --parameters sshPublicKey="$Key" sshClientIPv4="$MyIP"
# Review the output, price, quota and supported VM size first.
# Only if you intentionally want to create the billable VM:
az deployment group create --resource-group $Group --template-file infra/azure/azuredeploy.json --parameters sshPublicKey="$Key" sshClientIPv4="$MyIP"
```

The ARM template is derived from inspected resource settings and checked for
JSON structure and credential-free defaults. It has not been validated
against a live Azure deployment or redeployed, to avoid billing. Regional
capacity, quota, API version or image changes may require adjustments.
If the declared VM or API version is unavailable, check the official Azure
template reference first; record any changes to the test environment.

After intentional provisioning, find the new IP in the portal and connect
using SSH. If Git is missing on the fresh Ubuntu VM, install it with
\`sudo apt-get update && sudo apt-get install -y git\`. Verify the new host key through the VM's trusted Azure management
channel before accepting the connection. Copy the project or clone the
`v2-anomaly-detection` branch.

```bash
git clone --branch v2-anomaly-detection https://github.com/shivangss01/Log-anomaly-detector-with-FastAPI-service.git
cd Log-anomaly-detector-with-FastAPI-service
bash infra/azure/bootstrap-vm.sh
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
```

In a separate local PowerShell window, open the tunnel (replace the address
with the **new** VM public IP and key path with the matching local private
key):

```powershell
ssh -N -o ExitOnForwardFailure=yes -i "$HOME/.ssh/id_ed25519" -L 18000:127.0.0.1:8000 azureuser@VM_PUBLIC_IP
```

Leave the tunnel open and use another local PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:18000/v2/summary
```

The original [staged experiment procedure](../../docs/STAGED_LOAD_BENCHMARK.md)
and `scripts/run_staged_benchmark.py` document authorized benchmarking.
The staged runner opens its own tunnel; close the manual tunnel first if
it uses the same local port. Never run load tests against the public demo.

When testing is over, save any needed artifacts, then stop/deallocate the VM.
To end ongoing charges for this restored environment, delete its dedicated
resource group only after verifying that it contains no data/resources you
need. Check that the VM, disk, public IP, and other related resources are gone.
Deallocation alone does not remove disk or public IP charges.

## Official references

- [Create a Linux VM with infrastructure as code](https://learn.microsoft.com/en-us/azure/virtual-machines/linux/quick-create-bicep)
- [Export Azure resource templates and limitations](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/export-template-portal)
- [Azure for Students](https://azure.microsoft.com/en-in/free/students/)
