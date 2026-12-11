# Support

pyDIGGS is free, open-source software maintained by volunteers. This page says where to
get help and which releases receive fixes, so that you can plan around it.

## Where to ask

| You have | Go to |
|---|---|
| A question about using pyDIGGS | The [documentation](https://xinp-hub.github.io/pydiggs/), then a [question issue](https://github.com/xinp-hub/pydiggs/issues/new/choose) |
| A bug, or a finding you believe is wrong | A [new issue](https://github.com/xinp-hub/pydiggs/issues/new/choose) |
| An idea for a feature | A [new issue](https://github.com/xinp-hub/pydiggs/issues/new/choose); [ROADMAP.md](ROADMAP.md) says what is in scope |
| A security problem | Private reporting only: [SECURITY.md](SECURITY.md) |
| A question about the DIGGS standard itself | The [DIGGS project](https://diggsml.org/) |

Issues are public. Do not attach confidential project data: cut a file down to the
smallest part that shows the problem and replace anything that is not yours to publish.

## What to expect

- Issues and pull requests are answered as time allows. There is no guaranteed response
  time, and no service-level agreement.
- Security reports are the exception: [SECURITY.md](SECURITY.md) commits to an
  acknowledgement within 5 working days and an assessment within 10.
- There is no paid support from the project.

## Which releases receive fixes

**Only the newest release.** Bug fixes and security fixes are made on the newest minor
release and published as a new release. Older releases are not patched, so the way to
get a fix is to upgrade.

To make upgrading safe, pyDIGGS follows [Semantic Versioning](https://semver.org/):

- within major version 1, a release does not remove or rename anything in the public
  Python API or the command line, and does not change which exception is raised;
- features marked **preview** in the documentation are the exception: they may change in
  any release, and the changelog says when they do;
- every change a user can notice is in the [changelog](CHANGELOG.md).

## Python versions and platforms

pyDIGGS supports the Python versions its tests run on, which are listed on
[PyPI](https://pypi.org/project/pydiggs/) and are currently 3.11 to 3.14, on Linux, macOS
and Windows. A Python version is dropped only in a release whose changelog says so.

## DIGGS versions

New work targets DIGGS 3.0.0 and later. Files of DIGGS 2.5.a and 2.6 are validated and
read as they are today, and nothing new is built for them; a security problem or a crash
on such a file is still fixed.

## If you need more than this

An organisation that depends on pyDIGGS and needs guaranteed response times, backported
fixes or a longer support period can maintain its own fork under the Apache License 2.0,
or get in touch through an issue to discuss what it needs. Helping to maintain the
project is the most direct way to secure its future: see [GOVERNANCE.md](GOVERNANCE.md).
