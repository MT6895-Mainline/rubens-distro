check 'VCP remoteproc' remoteproc mt6895-vcp
decoder=$(video_node video mtk-vcp-dec || true)
encoder=$(video_node video mtk-vcodec-enc || true)
check "Video decoder (${decoder:-missing})" test -n "$decoder"
check "Video encoder (${encoder:-missing})" test -n "$encoder"
