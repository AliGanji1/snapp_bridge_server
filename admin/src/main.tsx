import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import '@fontsource-variable/vazirmatn';
import { App } from './app';
import fa from './locales/fa.json';
import './styles.css';

const container = document.getElementById('root');
if (!container) throw new Error('Application root is missing');
document.title = fa.pageTitle;

createRoot(container).render(
  <StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>,
);
