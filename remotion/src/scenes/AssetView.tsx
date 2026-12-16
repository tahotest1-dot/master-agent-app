import React from 'react';
import {Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import type {IconName, SceneAsset} from '../types';

const FONT = "'Hind Siliguri','Noto Sans Bengali',sans-serif";

export const ICONS: Record<IconName, string> = {
  play: '▶', free: '🆓', check: '✅', warn: '⚠️', bell: '🔔',
  bolt: '⚡', gift: '🎁', clock: '⏰', phone: '📱',
  camera: '📸', battery: '🔋', chip: '🧠', star: '⭐', price: '💰',
  shield: '🛡️', speed: '🚀', cart: '🛒', heart: '❤️', thumb: '👍',
};

/** Entry animation wrapper: spring | slide | zoom | glow (glow = spring + pulsing shadow). */
const Entry: React.FC<{asset: SceneAsset; accent: string; children: React.ReactNode}> =
({asset, accent, children}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const s = spring({frame: frame - 4, fps, config: {damping: 13, stiffness: 170}});
  const entry = asset.entry ?? 'spring';
  let transform = `translateY(${(1 - s) * 70}px) scale(${0.82 + s * 0.18})`;
  if (entry === 'slide') transform = `translateX(${(1 - s) * 420}px)`;
  if (entry === 'zoom') transform = `scale(${0.45 + s * 0.55})`;
  const glowPulse = entry === 'glow' ? 46 + Math.sin(frame / 5) * 22 : 0;
  return (
    <div style={{opacity: s, transform, display: 'flex', flexDirection: 'column',
      alignItems: 'center', gap: 14,
      filter: entry === 'glow' ? `drop-shadow(0 0 ${glowPulse}px ${accent})` : undefined}}>
      {children}
      {asset.label ? (
        <div style={{fontFamily: FONT, fontWeight: 700, fontSize: 40, color: '#cfd3e6',
          textAlign: 'center'}}>{asset.label}</div>
      ) : null}
    </div>
  );
};

/** Drawn phone mockup — alive without any image. Optional src = screenshot inside screen. */
const PhoneMockup: React.FC<{asset: SceneAsset; accent: string; portrait: boolean}> =
({asset, accent, portrait}) => {
  const frame = useCurrentFrame();
  const float = Math.sin(frame / 14) * 10;           // gentle idle float = "alive"
  const tilt = Math.sin(frame / 22) * 2.2;           // slight 3D-ish sway
  const w = portrait ? 430 : 360;
  const h = Math.round(w * 2.02);
  return (
    <div style={{width: w, height: h, borderRadius: 58, padding: 14,
      background: 'linear-gradient(160deg,#3a3f5c,#14172a 55%,#262b47)',
      boxShadow: `0 34px 80px rgba(0,0,0,.6), 0 0 60px ${accent}55, inset 0 0 0 2px #ffffff22`,
      transform: `translateY(${float}px) rotate(${tilt}deg)`}}>
      <div style={{width: '100%', height: '100%', borderRadius: 46, overflow: 'hidden',
        position: 'relative',
        background: `radial-gradient(120% 80% at 50% 0%, ${accent}66 0%, #12162c 62%)`,
        display: 'flex', flexDirection: 'column', alignItems: 'center',
        justifyContent: 'center', gap: 18, padding: 34, boxSizing: 'border-box'}}>
        {/* notch */}
        <div style={{position: 'absolute', top: 14, width: 130, height: 26,
          borderRadius: 999, background: '#05060d'}} />
        {asset.src ? (
          <Img src={staticFile(asset.src)}
            style={{position: 'absolute', inset: 0, width: '100%', height: '100%',
              objectFit: 'cover'}} />
        ) : (
          <>
            <div style={{fontSize: 92}}>{ICONS.phone}</div>
            <div style={{fontFamily: FONT, fontWeight: 800, fontSize: 54, color: '#fff',
              textAlign: 'center', lineHeight: 1.3}}>
              {asset.screenText ?? 'নতুন ফোন'}
            </div>
            {asset.screenSub ? (
              <div style={{fontFamily: FONT, fontSize: 38, color: '#cfd3e6',
                textAlign: 'center', lineHeight: 1.4}}>{asset.screenSub}</div>
            ) : null}
            <div style={{marginTop: 8, fontFamily: FONT, fontWeight: 700, fontSize: 34,
              color: '#0f1220', background: accent, padding: '10px 34px',
              borderRadius: 999}}>দেখুন →</div>
          </>
        )}
        {/* moving glass shine */}
        <div style={{position: 'absolute', top: -80, bottom: -80, width: 150,
          left: `${-30 + ((frame * 2.2) % 170)}%`,
          background: 'linear-gradient(100deg, transparent, rgba(255,255,255,.16), transparent)',
          transform: 'rotate(14deg)', pointerEvents: 'none'}} />
      </div>
    </div>
  );
};

/** Animated bar chart (specs, price compare, battery, benchmark). Values 0–100. */
const Chart: React.FC<{asset: SceneAsset; accent: string; portrait: boolean}> =
({asset, accent, portrait}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const bars = (asset.bars ?? []).slice(0, 5);
  const maxW = portrait ? 760 : 980;
  return (
    <div style={{width: maxW, display: 'flex', flexDirection: 'column', gap: 26}}>
      {bars.map((b, i) => {
        const s = spring({frame: frame - 8 - i * 7, fps, config: {damping: 16, stiffness: 120}});
        const v = Math.max(0, Math.min(100, b.value));
        return (
          <div key={i} style={{display: 'flex', alignItems: 'center', gap: 22}}>
            <div style={{fontFamily: FONT, fontWeight: 700, fontSize: 40, color: '#fff',
              width: 240, textAlign: 'right'}}>{b.label}</div>
            <div style={{flex: 1, height: 46, borderRadius: 999, background: '#ffffff1c',
              overflow: 'hidden'}}>
              <div style={{height: '100%', width: `${v * s}%`, borderRadius: 999,
                background: `linear-gradient(90deg, ${accent}, #00E5FF)`,
                boxShadow: `0 0 26px ${accent}`}} />
            </div>
            <div style={{fontFamily: FONT, fontWeight: 800, fontSize: 42, color: accent,
              width: 110}}>{Math.round(v * s)}</div>
          </div>
        );
      })}
    </div>
  );
};

/** Image/logo with graceful drawn placeholder when src missing (never a broken render). */
const Picture: React.FC<{asset: SceneAsset; accent: string; portrait: boolean}> =
({asset, accent, portrait}) => {
  const frame = useCurrentFrame();
  const kenBurns = interpolate(frame, [0, 180], [1, 1.09], {extrapolateRight: 'clamp'});
  const w = portrait ? 820 : 900;
  const h = asset.type === 'logo' ? 420 : 560;
  if (!asset.src) {
    return (
      <div style={{width: w, height: h, borderRadius: 36, border: `4px dashed ${accent}`,
        background: '#ffffff10', display: 'flex', flexDirection: 'column',
        alignItems: 'center', justifyContent: 'center', gap: 16}}>
        <div style={{fontSize: 110}}>{asset.type === 'logo' ? '🏷️' : '🖼️'}</div>
        <div style={{fontFamily: FONT, fontWeight: 700, fontSize: 44, color: '#cfd3e6',
          textAlign: 'center', padding: '0 50px'}}>
          {asset.label ?? 'ছবি এখানে আসবে'}
        </div>
        <div style={{fontFamily: FONT, fontSize: 32, color: '#8b90ad'}}>
          (নিজের / ফ্রি-লাইসেন্স ছবি public/ ফোল্ডারে রাখুন)
        </div>
      </div>
    );
  }
  return (
    <div style={{width: w, height: h, borderRadius: 36, overflow: 'hidden',
      boxShadow: `0 30px 70px rgba(0,0,0,.55), 0 0 44px ${accent}44`,
      background: asset.type === 'logo' ? '#ffffff' : 'transparent',
      display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
      <Img src={staticFile(asset.src)}
        style={{width: '100%', height: '100%',
          objectFit: asset.type === 'logo' ? 'contain' : 'cover',
          transform: asset.type === 'logo' ? undefined : `scale(${kenBurns})`}} />
    </div>
  );
};

export const AssetView: React.FC<{asset: SceneAsset; accent: string; portrait: boolean}> =
({asset, accent, portrait}) => (
  <Entry asset={asset} accent={accent}>
    {asset.type === 'phone' ? <PhoneMockup asset={asset} accent={accent} portrait={portrait} />
      : asset.type === 'chart' ? <Chart asset={asset} accent={accent} portrait={portrait} />
      : asset.type === 'icon' ? (
          <div style={{fontSize: portrait ? 210 : 180,
            filter: 'drop-shadow(0 16px 34px rgba(0,0,0,.5))'}}>
            {ICONS[asset.icon ?? 'star']}
          </div>
        )
      : <Picture asset={asset} accent={accent} portrait={portrait} />}
  </Entry>
);
