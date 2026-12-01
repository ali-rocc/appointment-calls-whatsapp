param([ValidateRange(1, 65535)][int]$Port = 8787)
$ErrorActionPreference = 'Stop'

# Run once as a Windows administrator after setting data/network.json.
# Only this port, this PC's configured address, and its private subnet are allowed.
$configPath = Join-Path $PSScriptRoot 'data\network.json'
$lan = (Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json).lan
if ($lan -notmatch '^([0-9.]+)/([0-9]{1,2})$') { throw 'Configure a private IPv4 address/prefix in data/network.json first.' }
$lanAddress = $Matches[1]
$prefixLength = [int]$Matches[2]
$ip = [System.Net.IPAddress]::Parse($lanAddress)
$octets = $ip.GetAddressBytes()
$private = ($octets[0] -eq 10 -and $prefixLength -ge 8) -or
    ($octets[0] -eq 172 -and $octets[1] -ge 16 -and $octets[1] -le 31 -and $prefixLength -ge 12) -or
    ($octets[0] -eq 192 -and $octets[1] -eq 168 -and $prefixLength -ge 16)
if ($octets.Length -ne 4 -or -not $private -or $prefixLength -gt 32) { throw 'Only a private IPv4 subnet is supported.' }
$null = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $lanAddress -ErrorAction Stop
$networkOctets = for ($index = 0; $index -lt 4; $index++) {
    $bits = [Math]::Max(0, [Math]::Min(8, $prefixLength - 8 * $index))
    $mask = 256 - [Math]::Pow(2, 8 - $bits)
    $octets[$index] -band [int]$mask
}
$rule = @{
    Name = "MaqsamAppointments-LAN-$Port"
    DisplayName = 'Maqsam Appointments (local network)'
    Direction = 'Inbound'
    Action = 'Allow'
    Enabled = 'True'
    Protocol = 'TCP'
    LocalPort = $Port
    LocalAddress = $lanAddress
    RemoteAddress = ($networkOctets -join '.') + '/' + $prefixLength
    Profile = @('Private', 'Domain')
}
if (Get-NetFirewallRule -Name $rule.Name -ErrorAction SilentlyContinue) {
    $rule.Remove('DisplayName')
    Set-NetFirewallRule @rule | Out-Null
} else {
    New-NetFirewallRule @rule | Out-Null
}
$savedRule = Get-NetFirewallRule -Name $rule.Name -ErrorAction Stop
$savedAddress = $savedRule | Get-NetFirewallAddressFilter
$savedPort = $savedRule | Get-NetFirewallPortFilter
@{
    name = $savedRule.Name
    enabled = [string]$savedRule.Enabled
    profile = [string]$savedRule.Profile
    direction = [string]$savedRule.Direction
    action = [string]$savedRule.Action
    local_address = $savedAddress.LocalAddress
    remote_address = $savedAddress.RemoteAddress
    protocol = $savedPort.Protocol
    local_port = $savedPort.LocalPort
    verified_at = (Get-Date).ToString('o')
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'data\network-firewall-status.json') -Encoding UTF8
Write-Host "Network access allowed at http://${lanAddress}:$Port for $($rule.RemoteAddress)."
