import artc, { AliRtcSdkChannelProfile, AliRtcSdkClientRole } from 'aliyun-rtc-sdk'

// Isolated provider test: no microphone, camera, user conversation, or storage.
let engine: ReturnType<typeof artc.getInstance> | null = null
const metrics = { joined: false, videoSubscribed: false, audioSubscribed: false, error: false }
const videos = new Map<string, HTMLVideoElement>()
export async function join(token: string, userId: string) {
  artc.setLogLevel(0)
  engine = artc.getInstance()
  engine.on('videoSubscribeStateChanged', (uid: string, _previous: number, state: number) => {
    if (state !== 3 || videos.has(uid)) return
    metrics.videoSubscribed = true
    const video = document.createElement('video')
    video.autoplay = true; video.muted = true; video.playsInline = true
    video.style.width = '480px'; document.body.appendChild(video)
    videos.set(uid, video); engine?.setRemoteViewConfig(video, uid, 1)
  })
  engine.on('audioSubscribeStateChanged', (_uid: string, _previous: number, state: number) => { metrics.audioSubscribed = state === 3 })
  engine.on('occurError', () => { metrics.error = true })
  engine.setChannelProfile(AliRtcSdkChannelProfile.AliRtcSdkInteractiveLive)
  await engine.setClientRole(AliRtcSdkClientRole.AliRtcSdkInteractive)
  engine.setDefaultSubscribeAllRemoteAudioStreams(true)
  engine.setDefaultSubscribeAllRemoteVideoStreams(true)
  await engine.publishLocalAudioStream(false)
  await engine.publishLocalVideoStream(false)
  await engine.enableLocalVideo(false)
  await engine.joinChannel(token, userId)
  metrics.joined = true
}
export function stats() {
  return { ...metrics, videos: [...videos.values()].map(v => ({ width: v.videoWidth, height: v.videoHeight, currentTime: v.currentTime, frames: v.getVideoPlaybackQuality().totalVideoFrames })) }
}
export async function leave() {
  if (engine) { await engine.leaveChannel(); engine.destroy(); engine = null }
  for (const v of videos.values()) { v.srcObject = null; v.remove() }
  videos.clear()
}
