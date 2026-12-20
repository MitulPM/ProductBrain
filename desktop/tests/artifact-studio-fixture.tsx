import React from 'react';
import {createRoot} from 'react-dom/client';
import {ArtifactStudio} from '../src/artifact-studio';
import {specimen} from '../src/artifact-studio-fixture-data';
import '../src/start.css';
createRoot(document.getElementById('root')!).render(<ArtifactStudio source={specimen} fixture/>);
