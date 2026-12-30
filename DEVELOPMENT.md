# Development notes

This is separate from the software I worked on at previous employers.

The demo bands are generated. The Indore example uses a real Sentinel-2 scene.

To work on it, install with `python -m pip install -e '.[dev]'` and run `python -m pytest -q`.
`python -m eo_pipeline --help` lists the commands. Each run needs a new output folder.

There is a Dockerfile, but I have not built or run the container yet.
The code is MIT. Data and model weights from others keep their own licences.
