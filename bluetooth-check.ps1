# 蓝牙鼠标诊断脚本 —— 双击运行（会自动请求管理员权限）
# 结果会保存到桌面：蓝牙诊断结果.txt

# 以管理员身份重新启动自己
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell.exe "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"" -Verb RunAs
    exit
}

$out = "$env:USERPROFILE\Desktop\蓝牙诊断结果.txt"
"" | Set-Content $out -Encoding UTF8

function W($s) { Add-Content $out -Value $s -Encoding UTF8; Write-Host $s }

W "================ 蓝牙诊断报告 ================"
W "生成时间: $(Get-Date)"
W "电脑: $env:COMPUTERNAME"
W "用户: $env:USERNAME"
W ""

W "===== 1. 蓝牙服务状态 (bthserv) ====="
try {
    Get-Service bthserv -ErrorAction Stop | Select-Object Name, Status, StartType | Format-Table -AutoSize | Out-String | ForEach-Object { W $_.TrimEnd() }
} catch { W "[未找到蓝牙服务 bthserv，可能蓝牙驱动未安装] $_" }
W ""

W "===== 2. 所有蓝牙设备（含状态/错误码） ====="
try {
    Get-PnpDevice -Class Bluetooth -ErrorAction Stop | Select-Object FriendlyName, Status, Problem, InstanceId | Format-Table -AutoSize -Wrap | Out-String | ForEach-Object { W $_.TrimEnd() }
} catch { W "[读取失败] $_" }
W ""

W "===== 3. 蓝牙适配器驱动信息 ====="
try {
    $adapters = Get-PnpDevice -Class Bluetooth -ErrorAction Stop | Where-Object { $_.InstanceId -match 'USB\\VID|PCI\\VEN' }
    if ($adapters) {
        foreach ($a in $adapters) {
            W "设备: $($a.FriendlyName)"
            W "状态: $($a.Status)  问题码: $($a.Problem)"
            try {
                Get-PnpDeviceProperty -InstanceId $a.InstanceId -KeyName 'DEVPKEY_Device_DriverVersion','DEVPKEY_Device_DriverProvider','DEVPKEY_Device_DriverDate' -ErrorAction SilentlyContinue | ForEach-Object { W ("  {0}: {1}" -f $_.KeyName, $_.Data) }
            } catch {}
            W ""
        }
    } else { W "[未检测到蓝牙适配器硬件，可能是蓝牙模块被禁用或驱动丢失]" }
} catch { W "[读取失败] $_" }
W ""

W "===== 4. 最近 15 条蓝牙相关系统日志 ====="
try {
    Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='*Bluetooth*','bthusb','BTHUSB','HidBth','BTHLE'} -MaxEvents 15 -ErrorAction SilentlyContinue | Select-Object TimeCreated, LevelDisplayName, Id, ProviderName, Message | Format-List | Out-String | ForEach-Object { W $_.TrimEnd() }
} catch { W "[读取日志失败] $_" }
W ""

W "===== 5. 蓝牙设置页可见的设备（通过注册表） ====="
try {
    $keys = Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices' -ErrorAction SilentlyContinue
    if ($keys) { $keys | ForEach-Object { W "已配对设备地址: $($_.PSChildName)" } } else { W "[注册表中未发现已配对设备记录]" }
} catch { W "[读取失败] $_" }
W ""

W "================ 诊断完成 ================"
W "请把本文件内容发给我，或把文件拖到对话框里。"

# 打开结果文件
Start-Process notepad.exe $out
Write-Host "`n诊断完成！结果已保存到桌面：蓝牙诊断结果.txt`n该文件已用记事本打开，请把内容发给我。" -ForegroundColor Green
Read-Host "按回车关闭窗口"
