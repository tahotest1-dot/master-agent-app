import React from 'react';
import {Composition} from 'remotion';
import {Video} from './Video';
import {totalSeconds, type VideoProps} from './types';
import sample from '../examples/sample.json';

const defaultProps = sample as VideoProps;

export const Root: React.FC = () => (
  <>
    <Composition id="Short" component={Video} width={1080} height={1920}
      fps={defaultProps.fps} durationInFrames={Math.round(totalSeconds(defaultProps) * defaultProps.fps)}
      defaultProps={defaultProps}
      calculateMetadata={({props}) => ({
        durationInFrames: Math.round(totalSeconds(props) * props.fps), fps: props.fps,
      })} />
    <Composition id="Long" component={Video} width={1920} height={1080}
      fps={defaultProps.fps} durationInFrames={Math.round(totalSeconds(defaultProps) * defaultProps.fps)}
      defaultProps={defaultProps}
      calculateMetadata={({props}) => ({
        durationInFrames: Math.round(totalSeconds(props) * props.fps), fps: props.fps,
      })} />
  </>
);
