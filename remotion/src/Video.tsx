import React from 'react';
import {AbsoluteFill, Audio, Sequence, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import type {VideoProps} from './types';
import {SceneView} from './scenes/SceneView';

const FONT = "'Hind Siliguri','Noto Sans Bengali',sans-serif";

const Subtitles: React.FC<{props: VideoProps; portrait: boolean}> = ({props, portrait}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const cue = props.subtitles.find((c) => t >= c.start && t < c.end);
  if (!cue) return null;
  return (
    <div style={{position: 'absolute', left: 40, right: 40,
      bottom: portrait ? 190 : 70, textAlign: 'center'}}>
      <span style={{fontFamily: FONT, fontWeight: 700, fontSize: portrait ? 52 : 46,
        color: '#fff', background: 'rgba(0,0,0,.62)', padding: '8px 26px',
        borderRadius: 16, lineHeight: 1.45,
        textShadow: '0 2px 8px rgba(0,0,0,.8)'}}>
        {cue.text}
      </span>
    </div>
  );
};

const Progress: React.FC<{accent: string}> = ({accent}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  return (
    <div style={{position: 'absolute', top: 0, left: 0, height: 10,
      width: `${(frame / durationInFrames) * 100}%`, background: accent}} />
  );
};

export const Video: React.FC<VideoProps> = (props) => {
  const {fps, width, height} = useVideoConfig();
  const portrait = height > width;
  let from = 0;
  return (
    <AbsoluteFill style={{background:
      `radial-gradient(120% 90% at 50% 20%, #1c2140 0%, #0f1220 60%, #090b16 100%)`}}>
      {/* subtle grid */}
      <AbsoluteFill style={{opacity: 0.14, backgroundImage:
        'linear-gradient(#ffffff22 1px, transparent 1px), linear-gradient(90deg,#ffffff22 1px, transparent 1px)',
        backgroundSize: '90px 90px'}} />
      {props.scenes.map((scene, i) => {
        const dur = Math.round(scene.seconds * fps);
        const seq = (
          <Sequence key={i} from={from} durationInFrames={dur}>
            <SceneView scene={scene} accent={props.accent} portrait={portrait} />
          </Sequence>
        );
        from += dur;
        return seq;
      })}
      {props.voice ? <Audio src={staticFile(props.voice)} /> : null}
      {/* music: put public/music.mp3 and set "music": true — volume kept low under voice.
          For true ducking, pre-duck the track or split into per-scene segments. */}
      {props.music ? <Audio src={staticFile('music.mp3')} volume={0.12} loop /> : null}
      <Subtitles props={props} portrait={portrait} />
      <Progress accent={props.accent} />
    </AbsoluteFill>
  );
};
