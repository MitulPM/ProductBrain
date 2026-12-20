"""Disposable signature comparison replay; Vite dev server and Chromium required."""
import os

from playwright.sync_api import expect, sync_playwright

base = os.environ.get('PRB047_BASE', 'http://127.0.0.1:4173')
executable = os.environ.get('PRB047_CHROMIUM', '/usr/bin/chromium')
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=executable, args=['--no-sandbox'])
    for width, layout in [(1280, ''), (320, ''), (320, '?fixed')]:
        page = browser.new_page(viewport={'width':width,'height':800})
        page.goto(base + '/tests/signature-diff-fixture.html' + layout)
        launch = page.get_by_role('button',name='Review guest commenting')
        launch.click()
        expect(page.get_by_role('rowheader')).to_have_count(4)
        for label in ('New guests','Earlier invitations','Paid editors','Enterprise exclusions'):
            expect(page.get_by_role('rowheader').filter(has_text=label)).to_be_visible()
        expect(page.get_by_text('Unless the signed enterprise terms bar guest participation.',exact=True)).to_have_count(2)
        expect(page.get_by_text('The signed enterprise exception has not been checked.',exact=True)).to_be_visible()
        assert page.locator('html').evaluate('(node) => node.scrollWidth <= node.clientWidth')
        scope = page.get_by_role('group',name='Choice for Earlier invitations')
        scope.get_by_role('radio',name='Include proposal').check()
        expect(page.get_by_text('Earlier invitations also needs a resolved selection for Enterprise exclusions.',exact=True)).to_be_visible()
        protection = page.get_by_role('region',name='Protected effects').get_by_role('listitem').first
        protection.focus()
        page.keyboard.press('Tab')
        read = page.get_by_role('button',name='Read original evidence for No extra paid seat, lines 4–4, citation 1')
        expect(read).to_be_focused()
        page.keyboard.press('Enter')
        expect(page.get_by_role('heading',name='Billing safeguard')).to_be_focused()
        expect(page.locator('pre')).to_have_text('Guest comments must not add a paid seat.')
        page.keyboard.press('Escape')
        expect(read).to_be_focused()
        page.get_by_role('button',name='Review selection').click()
        expect(page.get_by_role('heading',name='Selection preview')).to_be_focused()
        expect(page.get_by_text('Nothing has been applied or approved.',exact=True)).to_be_visible()
        page.get_by_role('button',name='Fixture: another session changed the policy').click()
        expect(page.get_by_role('alert')).to_contain_text('The revision changed')
        expect(page.get_by_text('Editors still have edit access.',exact=True)).to_have_count(2)
        page.get_by_role('button',name='Compare selection again').click()
        expect(page.get_by_text('No proposed outcomes selected.',exact=True)).to_be_visible()
        page.get_by_role('button',name='Back to review list').click()
        expect(launch).to_be_focused()
        page.close()
    browser.close()
