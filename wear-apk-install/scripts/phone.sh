#!/usr/bin/env bash
# Start or reuse the dedicated phone. Never select a physical phone or a watch.
set -euo pipefail
sdk=${ANDROID_HOME:-${ANDROID_SDK_ROOT:-"$HOME/Android/Sdk"}}
export ANDROID_HOME="$sdk"
adb="$sdk/platform-tools/adb"
emu="$sdk/emulator/emulator"
name=${WEAR_PHONE_AVD:-SpotifyCompanion}
[[ -x "$adb" && -x "$emu" ]] || { echo '请先配置 Android SDK 的 platform-tools 和 emulator。' >&2; exit 1; }
[[ "$name" =~ ^[A-Za-z0-9_.-]+$ ]] || exit 1

find_phone() {
    local serial avd
    while read -r serial; do
        avd=$("$adb" -s "$serial" emu avd name 2>/dev/null | tr -d '\r' | sed -n '1p') || continue
        if [[ "$avd" == "$name" ]]; then echo "$serial"; fi
    done < <("$adb" devices | awk '$1 ~ /^emulator-[0-9]+$/ && $2=="device" {print $1}')
}

phone=$(find_phone)
[[ "$phone" != *$'\n'* ]] || { echo "有多台同名模拟器，先核对目标。" >&2; exit 1; }
if [[ -z "$phone" ]]; then
    if [[ -z "${ANDROID_AVD_HOME:-}" ]]; then
        shopt -s nullglob
        matches=("$HOME"/文档/Codex/*/spotify-wear/work/wearavd/"$name".ini "$HOME"/.android/avd/"$name".ini)
        homes=()
        for file in "${matches[@]}"; do
            if [[ -f "$file" ]]; then homes+=("$(dirname "$file")"); fi
        done
        (( ${#homes[@]} <= 1 )) || { echo '同名 AVD 不止一台，请设置 ANDROID_AVD_HOME。' >&2; exit 1; }
        export ANDROID_AVD_HOME=${homes[0]:-"$HOME/.android/avd"}
    fi
    export ANDROID_AVD_HOME
    if [[ ! -f "$ANDROID_AVD_HOME/$name.ini" ]]; then
        echo "未找到 $name。按 SKILL.md 创建手机 AVD，或指定已有的 ANDROID_AVD_HOME 和 WEAR_PHONE_AVD。" >&2
        exit 2
    fi
    args=("$emu" -avd "$name" -no-boot-anim -no-snapshot -no-audio -gpu host -feature -Vulkan -camera-back none -camera-front none)
    if command -v systemd-run >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
        systemd-run --user --unit="wear-apk-$name" --collect --setenv="ANDROID_HOME=$sdk" \
            --setenv="ANDROID_AVD_HOME=$ANDROID_AVD_HOME" --setenv=QT_QPA_PLATFORM=xcb \
            --property=LimitCORE=0 "${args[@]}" >&2
    else
        umask 077
        nohup "${args[@]}" >"$ANDROID_AVD_HOME/$name.log" 2>&1 </dev/null &
    fi
fi
for ((i=0;i<90;i++)); do
    [[ -n "$phone" ]] || phone=$(find_phone)
    if [[ -n "$phone" && $("$adb" -s "$phone" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; then
        features=$("$adb" -s "$phone" shell pm list features)
        [[ "$features" == *android.hardware.touchscreen* && "$features" != *android.hardware.type.watch* ]] || {
            echo "请核对 $phone 的手机系统镜像。" >&2; exit 1;
        }
        printf '%s\n' "$phone"
        exit 0
    fi
    sleep 2
done
echo '启动超时。检查模拟器窗口、ADB 授权和启动日志，不要清空已有数据。' >&2
exit 1
