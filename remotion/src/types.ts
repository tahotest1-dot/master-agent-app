export type SceneType = 'hook' | 'point' | 'step' | 'warning' | 'cta';
export type IconName = 'play' | 'free' | 'check' | 'warn' | 'bell' | 'bolt' | 'gift' | 'clock' | 'phone'
  | 'camera' | 'battery' | 'chip' | 'star' | 'price' | 'shield' | 'speed' | 'cart' | 'heart' | 'thumb';

export type AssetType = 'phone' | 'icon' | 'image' | 'chart' | 'logo';
export type AssetSource = 'own' | 'generated' | 'free-license';
export type AssetEntry = 'spring' | 'slide' | 'zoom' | 'glow';

export interface ChartBar { label: string; value: number; } // value 0-100

export interface SceneAsset {
  type: AssetType;
  /** file inside public/ (image/logo/phone screen). Omit/null = drawn placeholder. */
  src?: string | null;
  /** REQUIRED: where asset came from. Render gate: license must be recorded. */
  source: AssetSource;
  /** REQUIRED for free-license: license name e.g. "CC0", "Unsplash License", "MIT". */
  license?: string;
  /** REQUIRED for free-license: source URL kept for proof. */
  sourceUrl?: string;
  entry?: AssetEntry;      // default spring
  icon?: IconName;         // for type=icon
  screenText?: string;     // for type=phone: text shown on drawn screen
  screenSub?: string;
  bars?: ChartBar[];       // for type=chart
  label?: string;          // caption under asset / logo name
  alt?: string;            // relevance note: why this visual fits the line
}

export interface Scene {
  type: SceneType;
  title: string;
  sub?: string;
  kicker?: string;
  highlight?: string[];
  icon?: IconName;
  step?: number;
  button?: string;
  asset?: SceneAsset;
  seconds: number;
}

export interface SubtitleCue { start: number; end: number; text: string; }

export type VideoType = 'tutorial' | 'advertising' | 'phone-review' | 'listicle' | 'news' | 'other';

export interface VideoProps {
  [key: string]: unknown;
  topic: string;
  videoType?: VideoType;
  accent: string;
  fps: number;
  music: boolean;
  sfx: boolean;
  voice: string | null; // file name inside public/, or null
  scenes: Scene[];
  subtitles: SubtitleCue[];
}

export const totalSeconds = (p: VideoProps) => p.scenes.reduce((a, s) => a + s.seconds, 0);
