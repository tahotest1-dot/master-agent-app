import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import type {Scene} from '../types';
import {AssetView, ICONS} from './AssetView';

const FONT = "'Hind Siliguri','Noto Sans Bengali',sans-serif";

// Kinetic title: each word springs up, highlight words in accent color.
const KineticTitle: React.FC<{text: string; highlight?: string[]; accent: string; size: number}> =
({text, highlight = [], accent, size}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const words = text.split(' ');
  return (
    <div style={{fontFamily: FONT, fontWeight: 800, fontSize: size, lineHeight: 1.25,
      color: '#fff', textAlign: 'center', padding: '0 60px'}}>
      {words.map((w, i) => {
        const s = spring({frame: frame - i * 3, fps, config: {damping: 14, stiffness: 160}});
        const hot = highlight.some((h) => w.includes(h));
        return (
          <span key={i} style={{display: 'inline-block', marginRight: size * 0.28,
            opacity: s, transform: `translateY(${(1 - s) * 40}px) scale(${0.9 + s * 0.1})`,
            color: hot ? accent : '#fff',
            textShadow: hot ? `0 0 34px ${accent}` : '0 4px 18px rgba(0,0,0,.55)'}}>
            {w}
          </span>
        );
      })}
    </div>
  );
};

export const SceneView: React.FC<{scene: Scene; accent: string; portrait: boolean}> =
({scene, accent, portrait}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const pop = spring({frame, fps, config: {damping: 11, stiffness: 180}});
  const fadeOut = interpolate(frame, [durationInFrames - 8, durationInFrames], [1, 0],
    {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const zoom = interpolate(frame, [0, durationInFrames], [1, 1.06]);
  const titleSize = scene.asset ? (portrait ? 72 : 68) : portrait ? 92 : 84;
  const isWarn = scene.type === 'warning';

  return (
    <AbsoluteFill style={{opacity: fadeOut, transform: `scale(${zoom})`,
      alignItems: 'center', justifyContent: 'center', gap: 34}}>
      {scene.kicker ? (
        <div style={{fontFamily: FONT, fontWeight: 700, fontSize: 44, letterSpacing: 2,
          color: '#0f1220', background: isWarn ? '#FFC107' : accent,
          padding: '10px 34px', borderRadius: 999, transform: `scale(${pop})`}}>
          {scene.kicker}
        </div>
      ) : null}

      {scene.asset ? (
        <AssetView asset={scene.asset} accent={isWarn ? '#FFC107' : accent} portrait={portrait} />
      ) : scene.type === 'step' && scene.step ? (
        <div style={{width: 130, height: 130, borderRadius: '50%', background: accent,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontFamily: FONT, fontWeight: 800, fontSize: 72, color: '#fff',
          transform: `scale(${pop})`, boxShadow: `0 0 50px ${accent}`}}>
          {scene.step}
        </div>
      ) : scene.icon ? (
        <div style={{fontSize: 120, transform: `scale(${pop})`,
          filter: 'drop-shadow(0 10px 26px rgba(0,0,0,.5))'}}>
          {ICONS[scene.icon] ?? '✨'}
        </div>
      ) : null}

      <KineticTitle text={scene.title} highlight={scene.highlight}
        accent={isWarn ? '#FFC107' : accent} size={titleSize} />

      {scene.sub ? (
        <div style={{fontFamily: FONT, fontSize: 48, color: '#cfd3e6', textAlign: 'center',
          padding: '0 80px', opacity: interpolate(frame, [12, 24], [0, 1],
            {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}}>
          {scene.sub}
        </div>
      ) : null}

      {scene.type === 'cta' && scene.button ? (
        <div style={{fontFamily: FONT, fontWeight: 800, fontSize: 52, color: '#fff',
          background: '#FF0033', padding: '22px 64px', borderRadius: 999,
          transform: `scale(${pop * (1 + Math.sin(frame / 6) * 0.03)})`,
          boxShadow: '0 12px 40px rgba(255,0,51,.45)'}}>
          {scene.button}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
