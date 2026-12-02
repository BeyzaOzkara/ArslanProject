
(() => {
    const catalog = JSON.parse(document.getElementById('offer-catalog').textContent);
    const grid = document.getElementById('candidate-grid');
    const rows = document.getElementById('candidate-rows');
    const count = grid.querySelector('[name="form-TOTAL_FORMS"]');
    const template = document.getElementById('candidate-empty');
    const status = document.getElementById('candidate-status');
    const presses = [...new Set(catalog.dies.map(die => die.press))];

    function options(select, entries, value = '') {
        select.replaceChildren(new Option('—', ''), ...entries.map(([id, label]) => new Option(label, id)));
        select.value = value;
    }

    function init(row) {
        const field = key => row.querySelector('[name$="-' + key + '"]');
        const press = row.querySelector('[data-press]');
        const diameter = row.querySelector('[data-diameter]');
        const length = row.querySelector('[data-length]');
        const bolster = row.querySelector('[data-bolster]');
        const dieField = field('die');
        const bolsterField = field('bolster');
        const hasBolster = field('has_bolster');
        const initialDie = catalog.dies.find(die => String(die.id) === dieField.value);
        const initialBolster = bolsterField.value;
        options(press, presses.map(value => [value, value]), initialDie?.press);

        function filterSizes(diameterValue, lengthValue) {
            const dies = catalog.dies.filter(die => die.press === press.value);
            options(diameter, [...new Set(dies.map(die => die.diameter))].map(d => [d, d]), diameterValue);
            options(length, dies.filter(die => die.diameter === diameter.value)
                .map(die => [die.id, die.length]), lengthValue);
        }

        function refreshBolsters(selected) {
            const choices = hasBolster.value === 'true' ? catalog.bolsters.filter(
                item => String(item.die_id) === dieField.value) : [];
            options(bolster, choices.map(item => [item.id, 'Ø' + item.diameter + ' × ' + item.length
                + (item.ring ? ' · Ring ' + item.ring : '')]), selected);
            bolster.disabled = hasBolster.value !== 'true';
            const die = catalog.dies.find(item => String(item.id) === dieField.value);
            row.querySelector('[data-ring]').textContent = die?.ring ? 'Ring ' + die.ring + ' mm' : '';
        }

        function refreshPrices(updateDie = false, updateBolster = false) {
            const dieMatch = catalog.diePrices.find(price => String(price.die_id) === dieField.value
                && price.kind === field('kind').value && price.category === field('category').value.trim());
            const bolsterMatch = catalog.bolsterPrices.find(price => String(price.bolster_id) === bolsterField.value);
            if (updateDie) {
                field('die_list_price').value = dieMatch?.price ?? '';
                field('die_price').value = dieMatch?.price ?? '';
            }
            if (updateBolster) {
                field('bolster_list_price').value = bolsterMatch?.price ?? '';
                field('bolster_price').value = bolsterMatch?.price ?? '';
            }
            const warnings = [];
            if (dieField.value && !dieMatch) warnings.push('Kalıp liste fiyatı bulunamadı.');
            if (bolsterField.value && !bolsterMatch) warnings.push('Bolster liste fiyatı bulunamadı.');
            row.querySelector('[data-price-warning]').textContent = warnings.join(' ');
            const diePrice = field('die_price').value;
            const bolsterPrice = field('bolster_price').value;
            const complete = diePrice !== '' && (hasBolster.value === 'false'
                || (hasBolster.value === 'true' && bolsterPrice !== ''));
            row.querySelector('[data-total]').textContent = complete
                ? (Number(diePrice) + (hasBolster.value === 'true' ? Number(bolsterPrice) : 0)).toFixed(2) : '—';
        }

        filterSizes(initialDie?.diameter, initialDie ? String(initialDie.id) : '');
        refreshBolsters(initialBolster);
        if (dieField.value && !initialDie) {
            row.querySelector('[data-ring]').textContent = 'Katalog seçimi pasif. Ölçüyü güncelleyin.';
        }
        refreshPrices();

        function changeDie() {
            dieField.value = length.value;
            bolsterField.value = '';
            refreshBolsters('');
            refreshPrices(true, true);
        }

        press.addEventListener('change', () => {
            filterSizes('', '');
            changeDie();
        });
        diameter.addEventListener('change', () => {
            filterSizes(diameter.value, '');
            changeDie();
        });
        length.addEventListener('change', changeDie);
        hasBolster.addEventListener('change', () => {
            bolsterField.value = '';
            refreshBolsters('');
            refreshPrices(false, true);
        });
        bolster.addEventListener('change', () => {
            bolsterField.value = bolster.value;
            refreshPrices(false, true);
        });
        field('kind').addEventListener('change', () => refreshPrices(true));
        field('category').addEventListener('change', () => refreshPrices(true));
        for (const key of ['die_price', 'bolster_price']) {
            field(key).addEventListener('input', () => refreshPrices());
        }
        return field;
    }

    function addRow() {
        const index = Number(count.value);
        if (index >= 60) {
            status.textContent = 'Bir YUDA için en fazla 60 satır eklenebilir.';
            return null;
        }
        const fragment = template.content.cloneNode(true);
        for (const element of fragment.querySelectorAll('[name], [id], [value], [for]')) {
            for (const attribute of ['name', 'id', 'value', 'for']) {
                if (element.hasAttribute(attribute)) {
                    element.setAttribute(attribute, element.getAttribute(attribute).replace('__prefix__', index));
                }
            }
        }
        const row = fragment.querySelector('[data-candidate]');
        rows.append(fragment);
        count.value = index + 1;
        return init(row);
    }

    for (const row of rows.querySelectorAll('[data-candidate]')) init(row);
    document.getElementById('candidate-add').addEventListener('click', () => addRow()?.('drawing').focus());
})();
