// Shared engine-domain types. The admin-facing types (settings, launch
// config, knowledge, offline-video jobs, TTS voice catalogs) retired with
// the engine pages they served.

export type PipelineMode = 'standard'

export interface ImageInfo {
  filename: string
  url: string
  size: number
  is_active: boolean
}

export type AvatarBackend = 'local_image' | 'baidu_xiling'

export interface BaiduXilingCharacterConfig {
  figure_id: string
  camera_id?: string
  preview_video_url?: string
  thumbnail_url?: string
  source_image_url?: string
  width?: number
  height?: number
}

export interface OfflineVideoTTSConfig {
  provider: string
  model?: string
  voice?: string
}

export interface AgentExtensionConfig {
  name?: string
  url: string
  enabled: boolean
}

export interface CharacterComponents {
  llm?: string
  asr?: string
  tts?: string
  tts_model?: string
}

export interface Character {
  id: string
  name: string
  description: string
  avatar_image: string
  avatar_backend: AvatarBackend
  baidu_xiling?: BaiduXilingCharacterConfig | null
  offline_video_tts?: OfflineVideoTTSConfig | null
  use_face_crop: boolean
  mode: PipelineMode
  voice_provider: string
  voice_type: string
  components: CharacterComponents
  speaking_style: string
  personality: string
  welcome_message: string
  system_prompt: string
  tags: string[]
  images: ImageInfo[]
  agent_extensions?: AgentExtensionConfig[]
  active_image: string
  image_mode: string
  created_at: string
  updated_at: string
}
