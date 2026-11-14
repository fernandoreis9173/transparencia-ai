import { ApplicationConfig, LOCALE_ID } from '@angular/core';
import { provideRouter } from '@angular/router';
import { provideHttpClient } from '@angular/common/http';
import { registerLocaleData } from '@angular/common';
import localePt from '@angular/common/locales/pt';
import { providePrimeNG } from 'primeng/config';
import Aura from '@primeuix/themes/aura';

import { routes } from './app.routes';

registerLocaleData(localePt, 'pt-BR');

export const appConfig: ApplicationConfig = {
  providers: [
    provideRouter(routes),
    provideHttpClient(),
    providePrimeNG({
      theme: {
        preset: Aura,
        options: { darkModeSelector: false },
      },
      translation: {
        emptyMessage: 'Nenhum registro encontrado',
        emptyFilterMessage: 'Nenhum resultado encontrado',
        clear: 'Limpar',
        apply: 'Aplicar',
        searchMessage: 'Resultados disponíveis',
      },
    }),
    { provide: LOCALE_ID, useValue: 'pt-BR' },
  ],
};
