# SPDX-License-Identifier: GPL-3.0-or-later
# Stock AYH3 camera contracts used by the host and guest supervisors.
# shellcheck shell=sh
# shellcheck disable=SC2034 # Read by the supervisors and kit builder.
allocator=/vendor/bin/hw/android.hardware.graphics.allocator-aidl-service-sgr
provider=/vendor/bin/hw/vendor.samsung.hardware.camera.provider-service_64
allocator_service=android.hardware.graphics.allocator.IAllocator/default
provider_service=android.hardware.camera.provider.ICameraProvider/internal/0
mapper_suffix=stableC-impl-sgr
mapper_library=/vendor/lib64/hw/mapper.$mapper_suffix.so
camera_hardware=s5e8855
hyper_library=android-camera-hyper.so
gyro_library=android-camera-gyro.so
allocator_uid=1000
camera_uid=1047
list_uid=2900
jpeg_gid=2901
# Keep the original deadline if the vendor lookup changes in a future image.
# Resident times start after setup and metering. Leave room for flush.
session_idle_seconds=20
session_max_seconds=40
session_max_shots=8
# Dedicated preview trial, one recording per approval.
session_video_seconds=4
session_call_seconds=15
session_video_max_seconds=300
# Includes the two AYH3 APEX images (44,126,208 bytes). Retained reports
# are copied outside this mount. Samples plus video.txt fit in another 6 MiB.
session_video_work_mib=51
session_video_reports_mib=3
session_video_reserve_mib=60
session_video_fps=30
session_clip_level=250
frame_client_seconds=75
# The video supervisor supplies the same duration to both namespaces.
if [ "${SINOPIA_CAMERA_STREAM-0}" = 1 ]; then
    video_seconds=${SINOPIA_VIDEO_SECONDS:-$session_video_seconds}
    case $video_seconds in ''|*[!0-9]*|0*) exit 2 ;; esac
    [ "$video_seconds" -le "$session_video_max_seconds" ] || exit 2
    frame_client_seconds=$((frame_client_seconds + video_seconds))
fi
frame_guest_seconds=$((frame_client_seconds + 30))
# Only an explicitly requested still runs metering previews.
focus_max_frames=24
focus_seconds=8
